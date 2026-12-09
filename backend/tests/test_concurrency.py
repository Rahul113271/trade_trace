"""Real independent PostgreSQL sessions, not mocked transaction concurrency."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from time import perf_counter
from uuid import uuid4

import psycopg
import pytest
from app.seed import BUYER, SELLER
from conftest import OPERATOR, call

pytestmark = pytest.mark.integration


def test_100_concurrent_shared_balance_settlements(db):
    trades = [uuid4() for _ in range(100)]
    with psycopg.connect(db) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO private.trades(id,label,buyer,seller,symbol,quantity,price_paise,deadline) VALUES(%s,'Contention demo',%s,%s,'INFY',1,10000,now()+interval '1 day')",
                [(t, BUYER, SELLER) for t in trades],
            )
            cur.executemany("INSERT INTO private.permissions VALUES(%s,'settle',%s)", [(OPERATOR, t) for t in trades])
    gate = Barrier(100)

    def post(tid):
        gate.wait(timeout=60)
        start = perf_counter()
        result = call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (tid, uuid4()))
        return result, perf_counter() - start

    start = perf_counter()
    with ThreadPoolExecutor(100) as pool:
        results = list(pool.map(post, trades))
    elapsed = perf_counter() - start
    assert sum(r['status'] == 'settled' for r, _ in results) == 80
    assert sum(r['status'] == 'insufficient_resources' for r, _ in results) == 20
    # Retry all 80 settled trades concurrently: no additional ledger batches.
    settled = [t for t, (r, _) in zip(trades, results) if r['status'] == 'settled']
    with ThreadPoolExecutor(20) as pool:
        replay = list(pool.map(lambda t: call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (t, uuid4())), settled))
    assert {r['batch_id'] for r in replay} == {r['batch_id'] for r, _ in results if r['status'] == 'settled'}
    with psycopg.connect(db) as conn:
        assert conn.execute('SELECT cash_paise FROM private.accounts WHERE id=%s', (BUYER,)).fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM private.batches WHERE kind='settlement'").fetchone()[0] == 80
        assert (
            conn.execute(
                "SELECT quantity FROM private.positions WHERE account_id=%s AND symbol='INFY'", (SELLER,)
            ).fetchone()[0]
            == 20
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM private.accounts a WHERE cash_paise<>coalesce((SELECT sum(delta) FROM private.entries e WHERE e.account_id=a.id AND asset='INR'),0)"
            ).fetchone()[0]
            == 0
        )
    timings = sorted(t for _, t in results)
    report = {
        'requests': 100,
        'concurrent_workers': 100,
        'settled': 80,
        'shortfalls': 20,
        'replays': 80,
        'duplicate_batches': 0,
        'overspends': 0,
        'elapsed_seconds': round(elapsed, 3),
        'p50_seconds': round(timings[49], 3),
        'p95_seconds': round(timings[94], 3),
        'scope': 'Local PostgreSQL function calls including connection time; not HTTP or hosted throughput',
    }
    print(json.dumps(report))
    if os.getenv('BENCHMARK_OUTPUT'):
        Path(os.environ['BENCHMARK_OUTPUT']).write_text(json.dumps(report, indent=2), encoding='utf-8')


def test_deliberate_reverse_lock_order_produces_deadlock(db):
    gate = Barrier(2)

    def reversed_locks(pair):
        try:
            with psycopg.connect(db) as conn:
                conn.execute("SET LOCAL deadlock_timeout='100ms'")
                conn.execute('SELECT id FROM private.accounts WHERE id=%s FOR UPDATE', (pair[0],))
                gate.wait(timeout=10)
                conn.execute('SELECT id FROM private.accounts WHERE id=%s FOR UPDATE', (pair[1],))
            return 'committed'
        except psycopg.errors.DeadlockDetected as exc:
            return exc.sqlstate

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(reversed_locks, [(BUYER, SELLER), (SELLER, BUYER)])) == ['40P01', 'committed']
