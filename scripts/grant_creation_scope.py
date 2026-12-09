"""Administrator-only provisioning of an explicit buyer/seller creation scope."""

import argparse
import os
from uuid import UUID

import psycopg

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ('operator', 'buyer', 'seller'):
        parser.add_argument('--' + name, type=UUID, required=True)
    args = parser.parse_args()
    with psycopg.connect(os.environ['MIGRATION_DATABASE_URL']) as conn:
        for account in (args.buyer, args.seller):
            if not conn.execute("SELECT 1 FROM private.accounts WHERE id=%s AND kind='client'", (account,)).fetchone():
                raise SystemExit('Both accounts must be clients')
            if not conn.execute(
                "SELECT 1 FROM private.permissions WHERE actor=%s AND permission='read' AND resource=%s",
                (args.operator, account),
            ).fetchone():
                raise SystemExit('Operator must already have read access to both accounts')
        conn.execute(
            'INSERT INTO private.creation_scopes VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',
            (args.operator, args.buyer, args.seller),
        )
    print('Creation scope provisioned; no balances changed')
