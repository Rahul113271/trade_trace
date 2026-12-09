from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from app.seed import BUYER, SELLER, seed
from conftest import AUDITOR, FUNDER, OPERATOR, call
from test_api import client, headers  # noqa: F401  (client is a pytest fixture)

ROOT = Path(__file__).resolve().parents[2]
CHECKER = UUID('152fc57c-ba0a-4a91-ad8b-9fc949de0438')
pytestmark = pytest.mark.integration


def test_demo_migration_preserves_journal_and_seeds_checker_once(db):
    with psycopg.connect(db) as conn:
        # Model the hosted Auth identity inside this disposable transaction only.
        conn.execute('CREATE SCHEMA IF NOT EXISTS auth')
        conn.execute('CREATE TABLE auth.users(id uuid PRIMARY KEY,email text)')
        conn.execute('INSERT INTO auth.users VALUES(%s,%s)', (CHECKER, 'operator2@gmail.com'))
        before = conn.execute('SELECT * FROM private.entries ORDER BY id').fetchall()
        sql = (ROOT / 'supabase/migrations/20261208063723_intake_demo_provisioning.sql').read_text(encoding='utf-8')
        conn.execute(sql)
        after = conn.execute('SELECT * FROM private.entries ORDER BY id').fetchall()
        assert after[: len(before)] == before and len(after) == len(before) + 26
        conn.execute(sql)
        assert conn.execute('SELECT * FROM private.entries ORDER BY id').fetchall() == after
        assert (
            conn.execute('SELECT count(*) FROM private.creation_scopes WHERE actor=%s', (CHECKER,)).fetchone()[0] == 1
        )
        assert (
            conn.execute(
                'SELECT count(*) FROM (SELECT batch_id,asset FROM private.entries GROUP BY batch_id,asset HAVING sum(delta)<>0) x'
            ).fetchone()[0]
            == 0
        )
        conn.execute('SET CONSTRAINTS ALL IMMEDIATE')
        conn.rollback()


def test_fresh_demo_supports_two_operators_and_all_reference_inventory(db):
    with psycopg.connect(db, autocommit=True) as conn:
        conn.execute('DROP SCHEMA private CASCADE')
        conn.execute((ROOT / 'database/10-schema.sql').read_text(encoding='utf-8'))
    from app.migrations import migrate

    with psycopg.connect(db) as conn:
        migrate(conn)
        seed(conn, OPERATOR, FUNDER, AUDITOR, CHECKER)
        assert conn.execute('SELECT count(*) FROM private.creation_scopes').fetchone()[0] == 2
        assert (
            conn.execute(
                'SELECT count(*) FROM private.positions WHERE account_id=%s AND quantity=1000', (SELLER,)
            ).fetchone()[0]
            == 13
        )
    assert len(call(db, CHECKER, 'SELECT private.creation_options()')) == 1
    assert call(db, AUDITOR, 'SELECT count(*) FROM private.reconciliation_view WHERE balance<>journal_balance') == 0


def test_new_checker_with_no_trades_is_operator_in_dashboard(client, db):
    with psycopg.connect(db) as conn:
        conn.execute('INSERT INTO private.creation_scopes VALUES(%s,%s,%s)', (CHECKER, BUYER, SELLER))
        conn.execute(
            "INSERT INTO private.permissions VALUES(%s,'read',%s),(%s,'read',%s)", (CHECKER, BUYER, CHECKER, SELLER)
        )
    result = client.get('/dashboard', headers=headers(CHECKER)).json()
    assert result['capabilities']['can_settle'] and not result['trades']


def test_audit_helper_rejects_out_of_scope_reference(db):
    with psycopg.connect(db) as conn:
        conn.execute('INSERT INTO private.creation_scopes VALUES(%s,%s,%s)', (OPERATOR, BUYER, SELLER))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(db, OPERATOR, "SELECT private.log_ingestion('BROKER_SIM','bogus',%s,'accepted',NULL,NULL)", (uuid4(),))
