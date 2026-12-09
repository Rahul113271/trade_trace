"""Write a demo executed-trade CSV with deadlines that are valid right now.

The API only accepts deadlines in the next 48 hours, so a static file goes stale.
Usage: python scripts/make_demo_csv.py [--errors] [--out samples/demo_trades.csv]
Buyer/seller default to the provisioned demo pair (Meridian Capital -> Atlas Securities).
"""

import argparse
import csv
import os
from datetime import UTC, datetime, timedelta

BUYER = '10000000-0000-0000-0000-000000000001'
SELLER = '10000000-0000-0000-0000-000000000002'
FIELDS = ('source', 'external_trade_ref', 'label', 'buyer', 'seller', 'symbol', 'quantity', 'price_paise', 'deadline')
# (symbol, quantity, price_paise): every price is on the 5-paise tick and inside the +/-20% band.
TRADES = [
    ('INFY', 10, 100000),
    ('RELIANCE', 5, 150500),
    ('TCS', 3, 401000),
    ('HDFCBANK', 8, 179500),
    ('SBIN', 20, 80250),
    ('ITC', 25, 45100),
    ('TITAN', 2, 321000),
    ('TATASTEEL', 40, 15050),
]


def build(errors=False):
    base = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(hours=24)
    rows = []
    for i, (symbol, qty, price) in enumerate(TRADES, 1):
        rows.append(
            dict(
                source='CSV_SIM',
                external_trade_ref=f'DEMO-{base:%m%d%H}-{i:03d}',
                label=f'{symbol} block',
                buyer=BUYER,
                seller=SELLER,
                symbol=symbol,
                quantity=qty,
                price_paise=price,
                deadline=(base + timedelta(hours=i % 4)).isoformat(),
            )
        )
    if errors:  # one row outside the price band, one unknown symbol: shows per-row rejection
        rows[2]['price_paise'] = 1
        rows[5]['symbol'] = 'NOTREAL'
    return rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--errors', action='store_true', help='include two invalid rows')
    parser.add_argument('--out', default='samples/demo_trades.csv')
    args = parser.parse_args()
    os.makedirs(os.path.dirname(args.out) or '.', exist_ok=True)
    with open(args.out, 'w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(build(args.errors))
    print('wrote', args.out)
