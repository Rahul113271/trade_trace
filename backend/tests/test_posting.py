from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from app.seed import BUYER, TRADE_B
from conftest import AUDITOR, FUNDER, OPERATOR, OUTSIDER, call

pytestmark = pytest.mark.integration


def fund(db):
    return call(db, FUNDER, 'SELECT private.top_up(%s,200000,%s)', (BUYER, uuid4()))


def settle(db, trade=TRADE_B, rid=None):
    return call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (trade, rid or uuid4()))


def assert_reconciled(db):
    with psycopg.connect(db) as conn:
        conn.execute("SELECT set_config('app.actor',%s,true)", (str(AUDITOR),))
        assert (
            conn.execute('SELECT count(*) FROM private.reconciliation_view WHERE balance<>journal_balance').fetchone()[
                0
            ]
            == 0
        )
        assert (
            conn.execute(
                'SELECT count(*) FROM (SELECT batch_id,asset FROM private.entries GROUP BY batch_id,asset HAVING sum(delta)<>0) x'
            ).fetchone()[0]
            == 0
        )


def test_shortfall_funding_and_same_trade_concurrent_retries(db):
    rid = uuid4()
    failed = settle(db, rid=rid)
    assert failed == {'status': 'insufficient_resources', 'cash_shortfall_paise': 200000, 'shares_shortfall': 0}
    with psycopg.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM private.batches WHERE kind='settlement'").fetchone()[0] == 0
    fund(db)
    assert settle(db, rid=rid) == failed  # new attempt requires a new key
    barrier = Barrier(2)

    def retry(_):
        barrier.wait()
        return settle(db)

    with ThreadPoolExecutor(2) as pool:
        a, b = list(pool.map(retry, range(2)))
    assert a == b and a['status'] == 'settled'
    with psycopg.connect(db) as conn:
        assert conn.execute('SELECT count(*) FROM private.batches WHERE trade_id=%s', (TRADE_B,)).fetchone()[0] == 1
        assert conn.execute(
            'SELECT asset,count(*) FROM private.entries WHERE batch_id=%s GROUP BY asset ORDER BY asset',
            (a['batch_id'],),
        ).fetchall() == [('INFY', 2), ('INR', 2)]
    assert_reconciled(db)


def test_same_request_and_conflicting_payload(db):
    rid = uuid4()
    first = call(db, FUNDER, 'SELECT private.top_up(%s,200000,%s)', (BUYER, rid))
    assert call(db, FUNDER, 'SELECT private.top_up(%s,200000,%s)', (BUYER, rid)) == first
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        call(db, FUNDER, 'SELECT private.top_up(%s,300000,%s)', (BUYER, rid))
    assert_reconciled(db)


@pytest.mark.parametrize('actor', [AUDITOR, OUTSIDER, FUNDER])
def test_no_settlement_permission(db, actor):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, actor, 'SELECT private.settle(%s,%s)', (TRADE_B, uuid4()))


def test_operator_cannot_fund_and_outsider_cannot_read(db):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, OPERATOR, 'SELECT private.top_up(%s,200000,%s)', (BUYER, uuid4()))
    assert call(db, OUTSIDER, 'SELECT count(*) FROM private.trade_view') == 0
    assert call(db, OUTSIDER, 'SELECT count(*) FROM private.reconciliation_view') == 0


def test_two_trades_cannot_overspend_shared_buyer(db):
    fund(db)
    other = uuid4()
    with psycopg.connect(db) as conn:
        conn.execute(
            "INSERT INTO private.trades SELECT %s,'Trade C',buyer,seller,symbol,quantity,price_paise,deadline,'open' FROM private.trades WHERE id=%s",
            (other, TRADE_B),
        )
        conn.execute("INSERT INTO private.permissions VALUES(%s,'settle',%s)", (OPERATOR, other))
    barrier = Barrier(2)

    def retry(tid):
        barrier.wait()
        return settle(db, tid)['status']

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(retry, [TRADE_B, other]))
    assert sorted(results) == ['insufficient_resources', 'settled']
    assert_reconciled(db)


def test_forced_mid_posting_error_rolls_back_everything(db):
    fund(db)
    with psycopg.connect(db) as conn:
        conn.execute("""CREATE FUNCTION private.force_failure() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN IF NEW.asset='INFY' THEN RAISE EXCEPTION 'forced failure'; END IF; RETURN NEW; END $$""")
        conn.execute(
            'CREATE TRIGGER injected_failure BEFORE INSERT ON private.entries FOR EACH ROW EXECUTE FUNCTION private.force_failure()'
        )
    with pytest.raises(psycopg.errors.RaiseException):
        settle(db)
    with psycopg.connect(db) as conn:
        assert conn.execute('SELECT cash_paise FROM private.accounts WHERE id=%s', (BUYER,)).fetchone()[0] == 1000000
        assert conn.execute("SELECT count(*) FROM private.batches WHERE kind='settlement'").fetchone()[0] == 0
        assert conn.execute('SELECT status FROM private.trades WHERE id=%s', (TRADE_B,)).fetchone()[0] == 'open'
    assert_reconciled(db)


@pytest.mark.parametrize(
    'sql',
    [
        'UPDATE private.accounts SET cash_paise=999999',
        'DELETE FROM private.entries',
        "INSERT INTO private.permissions VALUES(gen_random_uuid(),'fund',gen_random_uuid())",
        "SELECT private.begin_request('fund',gen_random_uuid(),'{}'::jsonb)",
    ],
)
def test_app_cannot_bypass_posting(db, sql):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, OPERATOR, sql)


def test_scorer_cannot_post(db):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (TRADE_B, uuid4()), role='tt_scorer')
    assert call(db, OPERATOR, 'SELECT count(*) FROM private.feature_snapshot', role='tt_scorer') == 1


def test_lost_response_replay_and_scoring_disabled(db):
    fund(db)
    rid = uuid4()
    first = settle(db, rid=rid)  # discard response, as after network timeout
    replay = settle(db, rid=rid)
    assert first == replay
    with psycopg.connect(db) as conn:
        assert conn.execute('SELECT count(*) FROM private.scores').fetchone()[0] == 0
    assert_reconciled(db)


def test_write_limit_is_shared_by_connections(db):
    for _ in range(30):
        assert call(db, OPERATOR, 'SELECT private.consume_write_limit()')
    assert not call(db, OPERATOR, 'SELECT private.consume_write_limit()')


def test_insufficient_shares_does_not_transfer_cash(db):
    fund(db)
    with psycopg.connect(db) as conn:
        # A larger trade has enough cash only after extra funding, but lacks shares.
        conn.execute('UPDATE private.trades SET quantity=101,price_paise=100 WHERE id=%s', (TRADE_B,))
    result = settle(db)
    assert result['shares_shortfall'] == 1 and result['cash_shortfall_paise'] == 0
    with psycopg.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM private.batches WHERE kind='settlement'").fetchone()[0] == 0
    assert_reconciled(db)


def test_lock_timeout_rolls_back_request_and_retry_is_safe(db):
    fund(db)
    rid = uuid4()
    with psycopg.connect(db) as blocker:
        blocker.execute('SELECT id FROM private.accounts WHERE id=%s FOR UPDATE', (BUYER,))
        with pytest.raises(psycopg.errors.LockNotAvailable), psycopg.connect(db) as contender:
            contender.execute('SET LOCAL ROLE tt_app')
            contender.execute("SELECT set_config('app.actor',%s,true)", (str(OPERATOR),))
            contender.execute("SET LOCAL lock_timeout='100ms'")
            contender.execute('SELECT private.settle(%s,%s)', (TRADE_B, rid))
    result = settle(db, rid=rid)
    assert result['status'] == 'settled'
    assert settle(db, rid=rid) == result
    assert_reconciled(db)


def test_concurrent_same_funding_key_posts_once(db):
    rid = uuid4()
    barrier = Barrier(2)

    def topup(_):
        barrier.wait()
        return call(db, FUNDER, 'SELECT private.top_up(%s,200000,%s)', (BUYER, rid))

    with ThreadPoolExecutor(2) as pool:
        a, b = list(pool.map(topup, range(2)))
    assert a == b
    with psycopg.connect(db) as conn:
        assert conn.execute('SELECT cash_paise FROM private.accounts WHERE id=%s', (BUYER,)).fetchone()[0] == 1000000
    assert_reconciled(db)
