"""Restore actual posted data into a new database; never use hosted credentials."""

import shutil
import sys
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from app.seed import BUYER, TRADE_B
from conftest import AUDITOR, FUNDER, OPERATOR, call
from psycopg import sql
from psycopg.conninfo import make_conninfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import restore_check


def test_client_environment_does_not_inherit_credentials(monkeypatch):
    monkeypatch.setenv('PGPASSWORD', 'must-not-leak')
    monkeypatch.setenv('PGSERVICE', 'wrong-server')
    env = restore_check.client_env('host=localhost dbname=clean_restore_test user=postgres')
    assert 'PGPASSWORD' not in env and 'PGSERVICE' not in env
    assert env['PGDATABASE'] == 'clean_restore_test'


@pytest.mark.integration
def test_posted_data_restore_and_replay(db, monkeypatch):
    if not shutil.which('pg_dump') or not shutil.which('pg_restore'):
        pytest.fail('Restore acceptance check requires pg_dump and pg_restore on PATH')
    rid = uuid4()
    failed = call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (TRADE_B, rid))
    call(db, FUNDER, 'SELECT private.top_up(%s,200000,%s)', (BUYER, uuid4()))
    success = call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (TRADE_B, uuid4()))
    name = 'tt_' + uuid4().hex[:12] + '_restore_test'
    target = make_conninfo(db, dbname=name)
    with psycopg.connect(db, autocommit=True) as admin:
        admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    try:
        monkeypatch.setenv('BACKUP_SOURCE_URL', db)
        monkeypatch.setenv('BACKUP_TARGET_URL', target)
        restore_check.main()
        assert call(target, OPERATOR, 'SELECT private.settle(%s,%s)', (TRADE_B, rid)) == failed
        assert call(target, OPERATOR, 'SELECT private.settle(%s,%s)', (TRADE_B, uuid4())) == success
        assert (
            call(target, AUDITOR, 'SELECT count(*) FROM private.reconciliation_view WHERE balance<>journal_balance')
            == 0
        )
        with psycopg.connect(target) as conn:
            assert conn.execute('SELECT count(*) FROM private.batches').fetchone()[0] == 3
            assert conn.execute('SELECT count(*) FROM private.entries').fetchone()[0] == 11
            assert not conn.execute("SELECT has_table_privilege('tt_app','private.entries','INSERT')").fetchone()[0]
        with pytest.raises(RuntimeError, match='refusing overwrite'):
            restore_check.main()
    finally:
        # Only the exact newly created database is removed, after all connections close.
        with psycopg.connect(db, autocommit=True) as admin:
            admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(name)))
