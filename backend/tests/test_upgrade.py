"""Upgrade populated legacy data, rather than only testing fresh installations."""
from pathlib import Path
from uuid import uuid4
import psycopg
import pytest
from app.migrations import migrate
from app.seed import seed,BUYER,TRADE_B
from conftest import OPERATOR,FUNDER,AUDITOR,call

pytestmark=pytest.mark.integration


def test_legacy_posted_data_survives_forward_upgrade(db):
    # This fixture is explicitly disposable; no hosted database is touched.
    with psycopg.connect(db,autocommit=True) as conn:
        conn.execute('DROP SCHEMA private CASCADE')
        conn.execute((Path(__file__).resolve().parents[2]/'database/10-schema.sql').read_text())
    with psycopg.connect(db) as conn:
        seed(conn,OPERATOR,FUNDER,AUDITOR)
    rid=uuid4()
    old=call(db,OPERATOR,'SELECT private.settle(%s,%s)',(TRADE_B,rid))
    call(db,FUNDER,'SELECT private.top_up(%s,200000,%s)',(BUYER,uuid4()))
    settled=call(db,OPERATOR,'SELECT private.settle(%s,%s)',(TRADE_B,uuid4()))
    with psycopg.connect(db) as conn:
        entries=conn.execute('SELECT * FROM private.entries ORDER BY id').fetchall()
        assert migrate(conn)
        assert conn.execute('SELECT * FROM private.entries ORDER BY id').fetchall()==entries
        assert migrate(conn)==[]
    assert call(db,OPERATOR,'SELECT private.settle(%s,%s)',(TRADE_B,rid))==old
    assert call(db,OPERATOR,'SELECT private.settle(%s,%s)',(TRADE_B,uuid4()))==settled
    assert call(db,AUDITOR,'SELECT count(*) FROM private.reconciliation_view WHERE balance<>journal_balance')==0
