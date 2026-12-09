"""Exercise owner RLS independently of the application's table privilege barrier."""

from uuid import uuid4

import psycopg
import pytest
from app.migrations import migrate
from app.seed import BUYER, TRADE_B
from conftest import AUDITOR, OPERATOR, OUTSIDER, call

pytestmark = pytest.mark.integration


def test_force_rls_and_default_deny_even_for_table_owner(db):
    with psycopg.connect(db) as conn:
        rows = conn.execute(
            "SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE nspname='private' AND relkind='r'"
        ).fetchall()
        assert len(rows) >= 11 and all(r[1] and r[2] for r in rows)
    for table in (
        'permissions',
        'accounts',
        'positions',
        'trades',
        'batches',
        'entries',
        'requests',
        'attempts',
        'scores',
        'journal_totals',
    ):
        assert call(db, OUTSIDER, f'SELECT count(*) FROM private.{table}', role='tt_owner') == 0
    assert call(db, OPERATOR, 'SELECT count(*) FROM private.trades', role='tt_owner') == 1


def test_user_a_cannot_read_or_modify_user_b_scope(db):
    other = uuid4()
    with psycopg.connect(db) as conn:
        conn.execute("INSERT INTO private.accounts VALUES(%s,'Other client','client',0)", (other,))
        conn.execute("INSERT INTO private.permissions VALUES(%s,'read',%s)", (OUTSIDER, other))
    assert call(db, OUTSIDER, 'SELECT count(*) FROM private.accounts', role='tt_owner') == 1
    assert call(db, OPERATOR, 'SELECT count(*) FROM private.accounts WHERE id=%s', (other,), role='tt_owner') == 0
    assert (
        call(
            db,
            OUTSIDER,
            'WITH changed AS (UPDATE private.accounts SET cash_paise=1 WHERE id=%s RETURNING id) SELECT count(*) FROM changed',
            (BUYER,),
            role='tt_owner',
        )
        == 0
    )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, OUTSIDER, 'SELECT private.settle(%s,%s)', (TRADE_B, uuid4()))


def test_auditor_cannot_write_even_through_owner_policies(db):
    assert (
        call(
            db,
            AUDITOR,
            "WITH changed AS (UPDATE private.trades SET status='settled' RETURNING id) SELECT count(*) FROM changed",
            role='tt_owner',
        )
        == 0
    )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(
            db,
            AUDITOR,
            "INSERT INTO private.batches(trade_id,kind,actor,request_id) VALUES(%s,'settlement',%s,%s)",
            (TRADE_B, AUDITOR, uuid4()),
            role='tt_owner',
        )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, OPERATOR, 'UPDATE private.accounts SET cash_paise=1')


def test_with_check_prevents_actor_spoofing(db):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(
            db,
            OPERATOR,
            "INSERT INTO private.attempts(trade_id,actor,request_id,outcome) VALUES(%s,%s,%s,'insufficient_resources')",
            (TRADE_B, OUTSIDER, uuid4()),
            role='tt_owner',
        )
    with psycopg.connect(db) as conn:
        conn.execute('SET LOCAL ROLE tt_owner')
        conn.execute("SELECT set_config('app.actor',%s,true)", (str(OPERATOR),))
        conn.execute("SELECT set_config('request.jwt.claim.sub',%s,true)", (str(OUTSIDER),))
        assert conn.execute('SELECT count(*) FROM private.trades').fetchone()[0] == 0


def test_migration_replay_and_checksum_protection(db, tmp_path):
    with psycopg.connect(db) as conn:
        assert migrate(conn) == []
    from app.migrations import MIGRATIONS

    for path in MIGRATIONS.glob('*.sql'):
        (tmp_path / path.name).write_text(path.read_text() + '\n-- edited after application')
    with psycopg.connect(db) as conn, pytest.raises(RuntimeError, match='checksum'):
        migrate(conn, tmp_path)
