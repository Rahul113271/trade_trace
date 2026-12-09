"""Run only against an empty demo database, using the migration/admin connection."""

import argparse
import os
from uuid import UUID

import psycopg

BUYER = UUID('10000000-0000-0000-0000-000000000001')
SELLER = UUID('10000000-0000-0000-0000-000000000002')
RESERVE = UUID('10000000-0000-0000-0000-000000000003')
EQUITY = UUID('10000000-0000-0000-0000-000000000004')
TRADE_B = UUID('20000000-0000-0000-0000-000000000001')


def seed(conn, operator, funder, auditor, checker=None):
    if checker is not None and len({operator, funder, auditor, checker}) != 4:
        raise ValueError('Use four distinct identities for the demo roles')
    if conn.execute('SELECT count(*) FROM private.accounts').fetchone()[0]:
        raise RuntimeError('Seed requires an empty demo database')
    with conn.cursor() as cur:
        cur.executemany(
            'INSERT INTO private.accounts VALUES(%s,%s,%s,%s)',
            [
                (BUYER, 'Meridian Capital', 'client', 800000),
                (SELLER, 'Atlas Securities', 'client', 0),
                (RESERVE, 'Simulation reserve', 'reserve', 100000000),
                (EQUITY, 'Opening equity', 'equity', -100800000),
            ],
        )
        cur.executemany(
            'INSERT INTO private.positions VALUES(%s,%s,%s)',
            [
                (BUYER, 'INFY', 0),
                (SELLER, 'INFY', 1000 if checker else 100),
                (EQUITY, 'INFY', -1000 if checker else -100),
            ],
        )
    batch = conn.execute(
        "INSERT INTO private.batches(kind,actor,request_id) VALUES('opening',%s,gen_random_uuid()) RETURNING id",
        (auditor,),
    ).fetchone()[0]
    with conn.cursor() as cur:
        cur.executemany(
            'INSERT INTO private.entries(batch_id,account_id,asset,delta) VALUES(%s,%s,%s,%s)',
            [
                (batch, BUYER, 'INR', 800000),
                (batch, RESERVE, 'INR', 100000000),
                (batch, EQUITY, 'INR', -100800000),
                (batch, SELLER, 'INFY', 1000 if checker else 100),
                (batch, EQUITY, 'INFY', -1000 if checker else -100),
            ],
        )
    conn.execute(
        "INSERT INTO private.trades VALUES(%s,'Trade B',%s,%s,'INFY',10,100000,clock_timestamp()+interval '24 hours','open')",
        (TRADE_B, BUYER, SELLER),
    )
    with conn.cursor() as cur:
        grants = [(operator, 'settle', TRADE_B), (funder, 'fund', BUYER)]
        grants += [
            (user, 'read', resource) for user in {operator, funder, auditor} for resource in [BUYER, SELLER, TRADE_B]
        ]
        grants += [(auditor, 'read', resource) for resource in [RESERVE, EQUITY]]
        cur.executemany('INSERT INTO private.permissions VALUES(%s,%s,%s) ON CONFLICT DO NOTHING', grants)
    if checker is not None:
        for (symbol,) in conn.execute(
            "SELECT symbol FROM private.securities WHERE active AND NOT synthetic AND symbol<>'INFY' ORDER BY symbol"
        ).fetchall():
            conn.execute(
                'INSERT INTO private.positions VALUES(%s,%s,0),(%s,%s,1000),(%s,%s,-1000)',
                (BUYER, symbol, SELLER, symbol, EQUITY, symbol),
            )
            conn.execute(
                'INSERT INTO private.entries(batch_id,account_id,asset,delta) VALUES(%s,%s,%s,1000),(%s,%s,%s,-1000)',
                (batch, SELLER, symbol, batch, EQUITY, symbol),
            )
        conn.execute(
            "INSERT INTO private.permissions VALUES(%s,'read',%s),(%s,'read',%s),(%s,'read',%s),(%s,'settle',%s)",
            (checker, BUYER, checker, SELLER, checker, TRADE_B, checker, TRADE_B),
        )
        conn.execute(
            'INSERT INTO private.creation_scopes VALUES(%s,%s,%s),(%s,%s,%s)',
            (operator, BUYER, SELLER, checker, BUYER, SELLER),
        )


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ['operator', 'funder', 'auditor', 'checker']:
        parser.add_argument('--' + name, type=UUID, required=True)
    args = parser.parse_args()
    with psycopg.connect(os.environ['ADMIN_DATABASE_URL']) as conn:
        seed(conn, args.operator, args.funder, args.auditor, args.checker)
    print('Trade B seeded. Buyer: INR 8,000; required: INR 10,000. Deadline: 24 hours from seed.')
