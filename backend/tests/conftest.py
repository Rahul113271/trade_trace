import os
from pathlib import Path
from uuid import UUID

import psycopg
import pytest
from app.migrations import migrate
from app.seed import seed

OPERATOR = UUID('30000000-0000-0000-0000-000000000001')
FUNDER = UUID('30000000-0000-0000-0000-000000000002')
AUDITOR = UUID('30000000-0000-0000-0000-000000000003')
OUTSIDER = UUID('30000000-0000-0000-0000-000000000004')


@pytest.fixture
def db():
    url = os.getenv('TEST_DATABASE_URL')
    if not url:
        pytest.skip('TEST_DATABASE_URL must point to a disposable database')
    # Refuse a production-looking DB. Schema is reset for every integration test.
    from psycopg.conninfo import conninfo_to_dict

    if not conninfo_to_dict(url).get('dbname', '').endswith('_test'):
        raise RuntimeError('Test database name must end with _test')
    with psycopg.connect(url, autocommit=True) as conn:
        for role in ['tt_app', 'tt_scorer', 'tt_owner']:
            if not conn.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', (role,)).fetchone():
                conn.execute(psycopg.sql.SQL('CREATE ROLE {} NOLOGIN').format(psycopg.sql.Identifier(role)))
        conn.execute('DROP SCHEMA IF EXISTS private CASCADE')
        conn.execute((Path(__file__).parents[2] / 'database/10-schema.sql').read_text())
    with psycopg.connect(url) as conn:
        migrate(conn)
        seed(conn, OPERATOR, FUNDER, AUDITOR)
    return url


def call(db, user, sql, args=(), role='tt_app'):
    with psycopg.connect(db) as conn:
        conn.execute(psycopg.sql.SQL('SET LOCAL ROLE {}').format(psycopg.sql.Identifier(role)))
        conn.execute("SELECT set_config('app.actor',%s,true)", (str(user),))
        row = conn.execute(sql, args).fetchone()
    return row[0] if row else None
