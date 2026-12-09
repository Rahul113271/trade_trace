from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from app.seed import BUYER, SELLER
from conftest import AUDITOR, FUNDER, OPERATOR, OUTSIDER, call

pytestmark = pytest.mark.integration
SQL = 'SELECT private.create_trade(%s,%s,%s,%s,%s,%s,%s,%s)'


def args(**changes):
    data = dict(
        rid=uuid4(),
        label='Trade E',
        buyer=BUYER,
        seller=SELLER,
        symbol='INFY',
        quantity=10,
        price=100000,
        deadline=datetime.now(UTC) + timedelta(hours=24),
    )
    data.update(changes)
    return tuple(data.values())


@pytest.fixture
def creation_db(db):
    with psycopg.connect(db) as conn:
        conn.execute('INSERT INTO private.creation_scopes VALUES(%s,%s,%s)', (OPERATOR, BUYER, SELLER))
    return db


def test_create_scopes_replay_and_no_movements(creation_db):
    db = creation_db
    with psycopg.connect(db) as conn:
        before = conn.execute('SELECT count(*) FROM private.entries').fetchone()[0]
    request = args()
    result = call(db, OPERATOR, SQL, request)
    assert call(db, OPERATOR, SQL, request) == result
    tid = result['trade_id']
    for actor in (OPERATOR, FUNDER, AUDITOR):
        assert call(db, actor, 'SELECT count(*) FROM private.trade_view WHERE id=%s', (tid,)) == 1
    assert call(db, OUTSIDER, 'SELECT count(*) FROM private.trade_view WHERE id=%s', (tid,)) == 0
    with psycopg.connect(db) as conn:
        assert conn.execute('SELECT count(*) FROM private.entries').fetchone()[0] == before
        assert conn.execute('SELECT count(*) FROM private.creation_requests').fetchone()[0] == 1
        assert (
            conn.execute('SELECT status FROM private.scoring_jobs WHERE trade_id=%s', (tid,)).fetchone()[0] == 'pending'
        )
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        call(db, OPERATOR, SQL, args(rid=request[0], quantity=11, deadline=request[-1]))


@pytest.mark.parametrize('actor', [FUNDER, AUDITOR, OUTSIDER])
def test_creation_denied(creation_db, actor):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(creation_db, actor, SQL, args())
    assert call(creation_db, actor, 'SELECT private.creation_options()') == []


@pytest.mark.parametrize(
    'changes',
    [
        {'quantity': 0},
        {'price': -1},
        {'symbol': 'UNKNOWN'},
        {'deadline': datetime.now(UTC) - timedelta(hours=1)},
        {'label': ' '},
        {'deadline': datetime.now(UTC) + timedelta(days=4)},
    ],
)
def test_creation_validation(creation_db, changes):
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        call(creation_db, OPERATOR, SQL, args(**changes))


def test_creation_cannot_escape_pair_or_write_tables(creation_db):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(creation_db, OPERATOR, SQL, args(buyer=SELLER, seller=BUYER))
    for table in ['creation_scopes', 'creation_requests', 'scoring_jobs', 'trades']:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            call(creation_db, OPERATOR, f'DELETE FROM private.{table}')
    assert call(creation_db, OUTSIDER, 'SELECT count(*) FROM private.creation_scopes', role='tt_creator') == 0


def test_job_rollback_and_role_isolation(creation_db):
    tid = call(creation_db, OPERATOR, SQL, args())['trade_id']
    with psycopg.connect(creation_db) as conn:
        conn.execute('SET LOCAL ROLE tt_scorer')
        job = conn.execute('SELECT private.next_score_job()').fetchone()[0]
        assert job['trade_id'] == tid and job['snapshot']['cash_coverage'] == 0.8
        conn.execute("SELECT private.finish_score_job(%s,'failed')", (tid,))
        conn.rollback()
    assert call(creation_db, OPERATOR, 'SELECT private.score_status(%s)', (tid,))['status'] == 'pending'
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(creation_db, OPERATOR, 'SELECT private.next_score_job()')
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(creation_db, OPERATOR, SQL, args(), role='tt_scorer')


def test_concurrent_duplicate_creation(creation_db):
    from concurrent.futures import ThreadPoolExecutor

    request = args()
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: call(creation_db, OPERATOR, SQL, request), range(8)))
    assert len({r['trade_id'] for r in results}) == 1
    with psycopg.connect(creation_db) as conn:
        assert conn.execute('SELECT count(*) FROM private.scoring_jobs').fetchone()[0] == 1
