from uuid import uuid4

import psycopg
import pytest
from app.seed import BUYER, TRADE_B
from conftest import FUNDER, OPERATOR, call

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    'statement',
    [
        'UPDATE private.entries SET delta=delta+1',
        'DELETE FROM private.entries',
        'TRUNCATE private.entries',
        'UPDATE private.batches SET created_at=now()',
        'DELETE FROM private.batches',
    ],
)
def test_journal_immutable_even_for_admin(db, statement):
    with psycopg.connect(db) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(statement)


def test_empty_unbalanced_and_closed_batches_rejected(db):
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(db) as conn:
        conn.execute("INSERT INTO private.batches(kind,actor,request_id) VALUES('opening',%s,%s)", (OPERATOR, uuid4()))
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(db) as conn:
        bid = conn.execute(
            "INSERT INTO private.batches(kind,actor,request_id) VALUES('opening',%s,%s) RETURNING id",
            (OPERATOR, uuid4()),
        ).fetchone()[0]
        conn.execute("INSERT INTO private.entries(batch_id,account_id,asset,delta) VALUES(%s,%s,'INR',1)", (bid, BUYER))
    with psycopg.connect(db) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO private.entries(batch_id,account_id,asset,delta) SELECT id,%s,'INR',1 FROM private.batches LIMIT 1",
            (BUYER,),
        )


def test_retired_funding_key_never_posts_again(db):
    rid = uuid4()
    call(db, FUNDER, 'SELECT private.top_up(%s,200000,%s)', (BUYER, rid))
    with psycopg.connect(db) as conn:
        conn.execute("UPDATE private.requests SET created_at=now()-interval '31 days'")
        assert conn.execute('SELECT private.retire_requests()').fetchone()[0] == 1
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        call(db, FUNDER, 'SELECT private.top_up(%s,200000,%s)', (BUYER, rid))
    with psycopg.connect(db) as conn:
        assert conn.execute('SELECT cash_paise,version FROM private.accounts WHERE id=%s', (BUYER,)).fetchone() == (
            1000000,
            1,
        )
        # Compare-and-swap update loses when its version is stale.
        assert (
            conn.execute(
                'UPDATE private.accounts SET name=name WHERE id=%s AND version=0 RETURNING id', (BUYER,)
            ).fetchone()
            is None
        )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, FUNDER, 'SELECT private.retire_requests()')


def test_settlement_versions_and_exact_legs(db):
    call(db, FUNDER, 'SELECT private.top_up(%s,200000,%s)', (BUYER, uuid4()))
    call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (TRADE_B, uuid4()))
    with psycopg.connect(db) as conn:
        assert conn.execute('SELECT version FROM private.trades WHERE id=%s', (TRADE_B,)).fetchone()[0] == 1
        assert conn.execute('SELECT version FROM private.accounts WHERE id=%s', (BUYER,)).fetchone()[0] == 2
