import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from app.seed import BUYER, SELLER
from conftest import AUDITOR, FUNDER, OPERATOR, OUTSIDER, call
from test_creation import SQL, args, creation_db  # noqa: F401  (creation_db is a pytest fixture)

pytestmark = pytest.mark.integration


def feed(ref='B-100', **changes):
    body = dict(
        label='Executed upstream',
        buyer=str(BUYER),
        seller=str(SELLER),
        symbol='INFY',
        quantity=10,
        price_paise=100000,
        deadline=(datetime.now(UTC) + timedelta(hours=24)).isoformat(),
    )
    body.update(changes)
    return ('BROKER_SIM', ref, json.dumps(body))


INGEST = 'SELECT private.ingest_trade(%s,%s,%s::jsonb)'


def test_capture_validate_fail_revalidate_settle_events(creation_db):
    db = creation_db
    tid = call(db, OPERATOR, SQL, args())['trade_id']
    with pytest.raises(psycopg.errors.InvalidParameterValue, match='Validate'):
        call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (tid, uuid4()))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, AUDITOR, 'SELECT private.validate_trade(%s)', (tid,))
    assert call(db, OPERATOR, 'SELECT private.validate_trade(%s)', (tid,))['status'] == 'VALIDATED'
    rid = uuid4()
    fail = call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (tid, rid))
    assert fail['status'] == 'insufficient_resources'
    assert call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (tid, rid)) == fail
    call(db, FUNDER, 'SELECT private.top_up(%s,200000,%s)', (BUYER, uuid4()))
    call(db, OPERATOR, 'SELECT private.validate_trade(%s)', (tid,))
    result = call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (tid, uuid4()))
    assert result['status'] == 'settled'
    with psycopg.connect(db) as conn:
        assert conn.execute(
            'SELECT state FROM private.trade_events WHERE trade_id=%s ORDER BY id', (tid,)
        ).fetchall() == [(s,) for s in ['CAPTURED', 'VALIDATED', 'FAILED', 'VALIDATED', 'SETTLED']]
        assert (
            conn.execute('SELECT settled_by FROM private.trade_intake WHERE trade_id=%s', (tid,)).fetchone()[0]
            == OPERATOR
        )
    assert call(db, AUDITOR, 'SELECT count(*) FROM private.reconciliation_view WHERE balance<>journal_balance') == 0


@pytest.mark.parametrize(
    'change,field',
    [
        ({'symbol': 'NIFTY50'}, 'symbol'),
        ({'quantity': 0}, 'quantity'),
        ({'price_paise': 0}, 'price_paise'),
        ({'price_paise': 120005}, 'price_paise'),
        ({'price_paise': 100001}, 'price_paise'),
        ({'deadline': '2000-01-01T00:00:00Z'}, 'deadline'),
        ({'deadline': '2030-01-01'}, 'deadline'),
        ({'buyer': str(SELLER)}, 'scope'),
        ({'buyer': str(uuid4())}, 'scope'),
        ({'quantity': '1.5'}, 'quantity/price_paise'),
    ],
)
def test_database_rejections_are_logged(creation_db, change, field):
    result = call(creation_db, OPERATOR, INGEST, feed(**change))
    assert result['status'] == 'rejected' and result['field'] == field
    with psycopg.connect(creation_db) as conn:
        assert conn.execute('SELECT count(*) FROM private.external_trades').fetchone()[0] == 0
        assert conn.execute('SELECT outcome FROM private.ingestion_log ORDER BY id').fetchall() == [
            ('received',),
            ('rejected',),
        ]


def test_external_reference_concurrent_dedup_and_conflict(creation_db):
    request = feed()
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(lambda _: call(creation_db, OPERATOR, INGEST, request), range(8)))
    assert sum(r['status'] == 'accepted' for r in rows) == 1
    assert sum(r['status'] == 'duplicate' for r in rows) == 7
    assert len({r['trade_id'] for r in rows}) == 1
    changed = json.loads(request[2])
    changed['quantity'] = 11
    assert call(creation_db, OPERATOR, INGEST, (request[0], request[1], json.dumps(changed)))['status'] == 'rejected'
    assert call(creation_db, OPERATOR, INGEST, request)['status'] == 'duplicate'
    assert call(creation_db, OUTSIDER, 'SELECT count(*) FROM private.ingestion_view') == 0
    for actor in (AUDITOR, FUNDER, OUTSIDER):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            call(creation_db, actor, INGEST, request)


def test_four_eyes_threshold_and_rls_cannot_bypass(creation_db):
    db = creation_db
    checker = uuid4()
    with psycopg.connect(db) as conn:
        conn.execute('INSERT INTO private.creation_scopes VALUES(%s,%s,%s)', (checker, BUYER, SELLER))
        conn.execute(
            "INSERT INTO private.permissions VALUES(%s,'read',%s),(%s,'read',%s)", (checker, BUYER, checker, SELLER)
        )
        # Lower the administrator configuration to test the exact boundary with the small demo balance.
        conn.execute('UPDATE private.intake_settings SET checker_threshold_paise=1000000')
    tid = call(db, OPERATOR, SQL, args())['trade_id']
    call(db, checker, 'SELECT private.validate_trade(%s)', (tid,))
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match='different operator'):
        call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (tid, uuid4()))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(
            db, OPERATOR, "UPDATE private.trades SET status='settled' WHERE id=%s RETURNING id", (tid,), role='tt_owner'
        )
    with psycopg.connect(db) as conn:
        conn.execute('UPDATE private.intake_settings SET checker_threshold_paise=999999999')
    # Configuration changes do not weaken already-captured approval requirements.
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (tid, uuid4()))
    call(db, FUNDER, 'SELECT private.top_up(%s,200000,%s)', (BUYER, uuid4()))
    assert call(db, checker, 'SELECT private.settle(%s,%s)', (tid, uuid4()))['status'] == 'settled'


def test_illegal_state_and_direct_access_denied(creation_db):
    tid = call(creation_db, OPERATOR, SQL, args())['trade_id']
    with psycopg.connect(creation_db) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE private.trade_intake SET state='SETTLED',settled_by=%s WHERE trade_id=%s", (OPERATOR, tid))
    for table in ['trade_intake', 'trade_events', 'external_trades', 'ingestion_log', 'securities', 'intake_settings']:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            call(creation_db, OPERATOR, f'DELETE FROM private.{table}')
    with psycopg.connect(creation_db) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute('TRUNCATE private.ingestion_log')


def test_duplicate_remains_replayable_after_reference_policy_change(creation_db):
    request = feed()
    first = call(creation_db, OPERATOR, INGEST, request)
    # Actual replay uses the original payload even after the security master changes.
    with psycopg.connect(creation_db) as conn:
        conn.execute("UPDATE private.securities SET active=false WHERE symbol='INFY'")
    second = call(creation_db, OPERATOR, INGEST, request)
    assert second == dict(status='duplicate', trade_id=first['trade_id'])
