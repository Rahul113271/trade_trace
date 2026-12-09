import json
import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from app.seed import BUYER, SELLER, TRADE_B
from conftest import AUDITOR, FUNDER, OPERATOR, call

pytestmark = pytest.mark.integration


def test_summary_matches_full_journal_after_post_and_rollback(db):
    call(db, FUNDER, 'SELECT private.top_up(%s,200000,%s)', (BUYER, uuid4()))
    call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (TRADE_B, uuid4()))
    with psycopg.connect(db) as conn:
        before = conn.execute('SELECT * FROM private.journal_totals ORDER BY account_id,asset').fetchall()
        conn.execute('SAVEPOINT incomplete')
        bid = conn.execute(
            "INSERT INTO private.batches(kind,actor,request_id) VALUES('opening',%s,%s) RETURNING id",
            (OPERATOR, uuid4()),
        ).fetchone()[0]
        conn.execute("INSERT INTO private.entries(batch_id,account_id,asset,delta) VALUES(%s,%s,'INR',1)", (bid, BUYER))
        conn.execute('ROLLBACK TO SAVEPOINT incomplete')
        assert conn.execute('SELECT * FROM private.journal_totals ORDER BY account_id,asset').fetchall() == before
        assert (
            conn.execute(
                'SELECT account_id,asset,sum(delta) FROM private.entries GROUP BY account_id,asset ORDER BY account_id,asset'
            ).fetchall()
            == before
        )
    assert call(db, AUDITOR, 'SELECT count(*) FROM private.reconciliation_view WHERE balance<>journal_balance') == 0


def test_scope_lookup_measured_plan(db):
    with psycopg.connect(db) as conn:
        conn.execute(
            "INSERT INTO private.trades(id,label,buyer,seller,symbol,quantity,price_paise,deadline) SELECT gen_random_uuid(),'Plan demo',%s,%s,'INFY',1,10000,now()+g*interval '1 minute' FROM generate_series(1,20000) g",
            (BUYER, SELLER),
        )
        conn.execute(
            "INSERT INTO private.permissions SELECT %s,'read',id FROM private.trades ON CONFLICT DO NOTHING",
            (OPERATOR,),
        )
        conn.execute('ANALYZE private.trades')
        conn.execute('ANALYZE private.permissions')
        # Isolated disposable fixture only: measure the exact same query/data both ways.
        improved_view = conn.execute("SELECT pg_get_viewdef('private.trade_view'::regclass,true)").fetchone()[0]
        improved_policy = conn.execute(
            "SELECT pg_get_expr(polqual,polrelid) FROM pg_policy WHERE polname='trade_read' AND polrelid='private.trades'::regclass"
        ).fetchone()[0]
        conn.execute(
            "ALTER POLICY trade_read ON private.trades USING(private.allowed('read',id) OR private.allowed('settle',id))"
        )
        conn.execute(
            "CREATE OR REPLACE VIEW private.trade_view WITH(security_barrier=true) AS SELECT t.id,t.label,t.buyer,t.seller,t.symbol,t.quantity,t.price_paise,t.deadline,t.status,private.allowed('settle',t.id) AS can_settle FROM private.trades t WHERE private.allowed('read',t.id)"
        )
        conn.execute("SELECT set_config('app.actor',%s,true)", (str(OPERATOR),))
        conn.execute('SET LOCAL ROLE tt_app')
        query = 'SELECT * FROM private.trade_view ORDER BY deadline,id LIMIT 50'
        before = conn.execute('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) ' + query).fetchone()[0][0]
        conn.execute('RESET ROLE')
        conn.execute('ALTER POLICY trade_read ON private.trades USING(' + improved_policy + ')')
        conn.execute('CREATE OR REPLACE VIEW private.trade_view WITH(security_barrier=true) AS ' + improved_view)
        conn.execute('SET LOCAL ROLE tt_app')
        after = conn.execute('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) ' + query).fetchone()[0][0]
        assert 'hashed SubPlan' in json.dumps(after)
        assert after['Plan']['Actual Rows'] == before['Plan']['Actual Rows'] == 50
    report = {
        'rows': 20001,
        'query': query,
        'before': before,
        'after': after,
        'note': 'Single local warm-cache execution per plan; not a stable latency SLA.',
    }
    print('Plan execution ms: before=', before['Execution Time'], 'after=', after['Execution Time'])
    if os.getenv('PLAN_OUTPUT'):
        Path(os.environ['PLAN_OUTPUT']).write_text(json.dumps(report, indent=2), encoding='utf-8')
