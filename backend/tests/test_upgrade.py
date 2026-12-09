"""Upgrade populated legacy data, rather than only testing fresh installations."""

from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from app.migrations import migrate
from app.seed import BUYER, TRADE_B, seed
from conftest import AUDITOR, FUNDER, OPERATOR, call

pytestmark = pytest.mark.integration


def test_legacy_posted_data_survives_forward_upgrade(db):
    # This fixture is explicitly disposable; no hosted database is touched.
    with psycopg.connect(db, autocommit=True) as conn:
        conn.execute('DROP SCHEMA private CASCADE')
        conn.execute((Path(__file__).resolve().parents[2] / 'database/10-schema.sql').read_text())
    with psycopg.connect(db) as conn:
        seed(conn, OPERATOR, FUNDER, AUDITOR)
    rid = uuid4()
    old = call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (TRADE_B, rid))
    call(db, FUNDER, 'SELECT private.top_up(%s,200000,%s)', (BUYER, uuid4()))
    settled = call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (TRADE_B, uuid4()))
    with psycopg.connect(db) as conn:
        entries = conn.execute('SELECT * FROM private.entries ORDER BY id').fetchall()
        assert migrate(conn)
        assert conn.execute('SELECT * FROM private.entries ORDER BY id').fetchall() == entries
        assert migrate(conn) == []
    assert call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (TRADE_B, rid)) == old
    assert call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (TRADE_B, uuid4())) == settled
    assert call(db, AUDITOR, 'SELECT count(*) FROM private.reconciliation_view WHERE balance<>journal_balance') == 0


def test_intake_upgrade_as_non_superuser_migration_admin(db, tmp_path):
    from app.migrations import MIGRATIONS

    for path in MIGRATIONS.glob('*.sql'):
        if path.name < '20261207134424':
            (tmp_path / path.name).write_text(path.read_text(encoding='utf-8'), encoding='utf-8')
    with psycopg.connect(db) as conn:
        conn.execute('DROP SCHEMA private CASCADE')
        conn.execute((Path(__file__).resolve().parents[2] / 'database/10-schema.sql').read_text())
        migrate(conn, tmp_path)
        conn.execute('CREATE ROLE tt_migration_test NOSUPERUSER BYPASSRLS')
        conn.execute('GRANT tt_owner,tt_creator TO tt_migration_test')
        conn.execute('GRANT USAGE,CREATE ON SCHEMA private TO tt_migration_test')
        # Hosted postgres already owns this pre-existing trigger function.
        conn.execute('GRANT EXECUTE ON FUNCTION private.reject_ledger_mutation() TO tt_migration_test')
        conn.execute('SET LOCAL ROLE tt_migration_test')
        assert not conn.execute('SELECT rolsuper FROM pg_roles WHERE rolname=current_user').fetchone()[0]
        conn.execute((MIGRATIONS / '20261207134424_executed_trade_intake.sql').read_text(encoding='utf-8'))
        assert conn.execute('SELECT count(*) FROM private.securities').fetchone()[0] == 13
        assert not conn.execute("SELECT has_schema_privilege('tt_creator','private','CREATE')").fetchone()[0]
        conn.execute('RESET ROLE')
        conn.rollback()
