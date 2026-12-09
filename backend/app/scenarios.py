"""Repeatable, non-overwriting interview scenarios; migration credentials only."""

import argparse
import os
from uuid import NAMESPACE_URL, UUID, uuid5

import psycopg

from .seed import EQUITY

BUYER = uuid5(NAMESPACE_URL, 'tradetrace/demo/buyer')
SELLER = uuid5(NAMESPACE_URL, 'tradetrace/demo/seller')


def seed_scenarios(conn, operator, funder, auditor):
    if conn.execute('SELECT 1 FROM private.accounts WHERE id=%s', (BUYER,)).fetchone():
        raise RuntimeError('Scenarios already exist; refusing duplicate opening funds')
    if not conn.execute('SELECT 1 FROM private.accounts WHERE id=%s', (EQUITY,)).fetchone():
        raise RuntimeError('Run baseline seed first')
    conn.execute(
        "INSERT INTO private.accounts(id,name,kind,cash_paise) VALUES(%s,'Cedar Asset Management','client',1500000),(%s,'Orion Securities','client',0)",
        (BUYER, SELLER),
    )
    conn.execute('UPDATE private.accounts SET cash_paise=cash_paise-1500000 WHERE id=%s', (EQUITY,))
    conn.execute(
        "INSERT INTO private.positions VALUES(%s,'TCS',0),(%s,'TCS',40),(%s,'TCS',-40)", (BUYER, SELLER, EQUITY)
    )
    bid = conn.execute(
        "INSERT INTO private.batches(kind,actor,request_id) VALUES('opening',%s,gen_random_uuid()) RETURNING id",
        (operator,),
    ).fetchone()[0]
    with conn.cursor() as cur:
        cur.executemany(
            'INSERT INTO private.entries(batch_id,account_id,asset,delta) VALUES(%s,%s,%s,%s)',
            [
                (bid, BUYER, 'INR', 1500000),
                (bid, EQUITY, 'INR', -1500000),
                (bid, SELLER, 'TCS', 40),
                (bid, EQUITY, 'TCS', -40),
            ],
        )
    ids = []
    for name, qty, price, hours in [
        ('Ready', 10, 100000, 24),
        ('Cash shortfall', 20, 100000, 12),
        ('Share shortfall', 50, 1000, 6),
        ('Overdue', 5, 100000, -1),
    ]:
        tid = uuid5(NAMESPACE_URL, 'tradetrace/demo/' + name)
        conn.execute(
            "INSERT INTO private.trades(id,label,buyer,seller,symbol,quantity,price_paise,deadline) VALUES(%s,%s,%s,%s,'TCS',%s,%s,now()+%s*interval '1 hour')",
            (tid, name, BUYER, SELLER, qty, price, hours),
        )
        conn.execute("INSERT INTO private.permissions VALUES(%s,'settle',%s)", (operator, tid))
        ids.append(tid)
    for user in (operator, funder, auditor):
        for resource in [BUYER, SELLER, *ids]:
            conn.execute("INSERT INTO private.permissions VALUES(%s,'read',%s)", (user, resource))
    conn.execute("INSERT INTO private.permissions VALUES(%s,'fund',%s)", (funder, BUYER))
    return ids


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ('operator', 'funder', 'auditor'):
        parser.add_argument('--' + name, type=UUID, required=True)
    args = parser.parse_args()
    with psycopg.connect(os.environ['ADMIN_DATABASE_URL']) as conn:
        seed_scenarios(conn, args.operator, args.funder, args.auditor)
    print('Created four shared-resource scenarios with balanced opening entries')
