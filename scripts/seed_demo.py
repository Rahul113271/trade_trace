"""Seed an empty, migrated demo database using locally stored configuration."""

import os
import sys
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
import psycopg
from app.seed import seed
from dotenv import load_dotenv


def main():
    load_dotenv(ROOT / '.env', override=False)
    connection_url = os.getenv('ADMIN_DATABASE_URL')
    if not connection_url:
        raise SystemExit(
            'Set ADMIN_DATABASE_URL privately in the root .env before provisioning. Never paste its password into chat.'
        )
    users = [
        UUID(os.environ[name])
        for name in ['DEMO_OPERATOR_UID', 'DEMO_FUNDER_UID', 'DEMO_AUDITOR_UID', 'DEMO_CHECKER_UID']
    ]
    if len(set(users)) != 4:
        raise SystemExit('Maker operator, checker operator, funding operator and auditor must be distinct users.')
    with psycopg.connect(connection_url, connect_timeout=10) as conn:
        if not conn.execute("SELECT to_regclass('private.accounts')").fetchone()[0]:
            raise SystemExit('The TradeTrace schema has not been installed. Run database provisioning first.')
        seed(conn, *users)
    print('Demo users mapped and Trade B created. Existing data was not overwritten.')


if __name__ == '__main__':
    main()
