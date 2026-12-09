from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier

import psycopg
import pytest
from app.seed import BUYER
from app.transactions import run_transaction


@pytest.mark.parametrize('error', [psycopg.errors.SerializationFailure, psycopg.errors.DeadlockDetected])
def test_aborted_transaction_retry_is_bounded(error):
    calls = []

    @contextmanager
    def connect():
        calls.append('new transaction')
        yield object()
        raise error('aborted at commit')

    with pytest.raises(error):
        run_transaction(connect, lambda conn: 'not yet committed')
    assert len(calls) == 3


def test_unknown_commit_is_never_replayed():
    calls = []

    @contextmanager
    def connect():
        calls.append(1)
        yield object()
        raise psycopg.OperationalError('connection lost at commit')

    with pytest.raises(psycopg.OperationalError):
        run_transaction(connect, lambda conn: 'unknown')
    assert len(calls) == 1


@pytest.mark.integration
def test_real_serializable_conflict_retries_entire_transaction(db):
    barrier = Barrier(2)

    @contextmanager
    def connect():
        with psycopg.connect(db) as conn:
            conn.isolation_level = psycopg.IsolationLevel.SERIALIZABLE
            yield conn

    def worker(_):
        attempts = []

        def edit(conn):
            attempts.append(1)
            name = conn.execute('SELECT name FROM private.accounts WHERE id=%s', (BUYER,)).fetchone()[0]
            if len(attempts) == 1:
                barrier.wait(timeout=10)
            conn.execute('UPDATE private.accounts SET name=%s WHERE id=%s', (name + '!', BUYER))

        run_transaction(connect, edit)
        return len(attempts)

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(worker, range(2))) == [1, 2]
    with psycopg.connect(db) as conn:
        assert conn.execute('SELECT name,version FROM private.accounts WHERE id=%s', (BUYER,)).fetchone() == (
            'Meridian Capital!!',
            2,
        )
