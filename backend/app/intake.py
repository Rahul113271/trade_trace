"""Bounded simulated-feed parsing; PostgreSQL owns capture and deduplication."""

import csv
import io

from psycopg.types.json import Jsonb

MAX_ROWS = 200
MAX_CSV_BYTES = 128 * 1024
CSV_FIELDS = (
    'source',
    'external_trade_ref',
    'label',
    'buyer',
    'seller',
    'symbol',
    'quantity',
    'price_paise',
    'deadline',
)


def parse_csv(text: str):
    if len(text.encode('utf-8')) > MAX_CSV_BYTES:
        raise ValueError('CSV exceeds 128 KiB')
    if '\x00' in text:
        raise ValueError('CSV contains a NUL character')
    try:
        reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff'), newline=''), strict=True)
        if (
            reader.fieldnames is None
            or len(reader.fieldnames) != len(CSV_FIELDS)
            or set(reader.fieldnames) != set(CSV_FIELDS)
        ):
            raise ValueError('CSV headers must be: ' + ','.join(CSV_FIELDS))
        rows = []
        for row in reader:
            if len(rows) >= MAX_ROWS:
                raise ValueError('CSV exceeds 200 data rows')
            number = reader.line_num
            if None in row or any(v is None for v in row.values()):
                rows.append({'row': number, 'error': 'Wrong number of columns', 'field': 'row'})
            else:
                rows.append(
                    {
                        'row': number,
                        'source': row.pop('source'),
                        'external_trade_ref': row.pop('external_trade_ref'),
                        'trade': row,
                    }
                )
        if not rows:
            raise ValueError('CSV contains no trades')
        return rows
    except csv.Error as exc:
        raise ValueError('Malformed CSV quoting or field size') from exc


def ingest_rows(conn, rows, atomic=False):
    """Savepoint rolls back *all* accepted captures, grants, jobs and keys on atomic rejection.

    Reports survive that rollback through a fresh append-only audit write in the
    outer transaction. Retrying partial imports is safe on source/reference.
    """
    # Reject callers without capture access even for a CSV containing only bad rows.
    if not conn.execute('SELECT private.creation_options() AS value').fetchone()['value']:
        from fastapi import HTTPException

        raise HTTPException(403, 'Permission denied')
    conn.execute('SAVEPOINT intake_batch')
    reports = []
    for item in rows:
        src, ref = item.get('source', 'CSV_SIM'), item.get('external_trade_ref')
        if 'error' in item:
            result = {'status': 'rejected', 'field': item['field'], 'error': item['error']}
            conn.execute('SELECT private.log_ingestion(%s,%s,NULL,%s,NULL,NULL)', (src, ref, 'received'))
            conn.execute(
                'SELECT private.log_ingestion(%s,%s,NULL,%s,%s,%s)',
                (src, ref, 'rejected', result['field'], result['error']),
            )
        else:
            result = conn.execute(
                'SELECT private.ingest_trade(%s,%s,%s) AS value', (src, ref, Jsonb(item['trade']))
            ).fetchone()['value']
        reports.append({'row': item['row'], 'source': src, 'external_trade_ref': ref, **result})
    rolled_back = atomic and any(r['status'] == 'rejected' for r in reports)
    if rolled_back:
        conn.execute('ROLLBACK TO SAVEPOINT intake_batch')
        # A duplicate can point to an earlier row created in this now-rolled-back batch.
        new_ids = {r['trade_id'] for r in reports if r['status'] == 'accepted'}
        for r in reports:
            if r['status'] == 'accepted' or r.get('trade_id') in new_ids:
                r.update(
                    status='rejected', field='batch', error='Atomic import rolled back because another row was rejected'
                )
                r.pop('trade_id', None)
            conn.execute(
                'SELECT private.log_ingestion(%s,%s,NULL,%s,NULL,NULL)',
                (r['source'], r['external_trade_ref'], 'received'),
            )
            conn.execute(
                'SELECT private.log_ingestion(%s,%s,%s,%s,%s,%s)',
                (r['source'], r['external_trade_ref'], r.get('trade_id'), r['status'], r.get('field'), r.get('error')),
            )
    conn.execute('RELEASE SAVEPOINT intake_batch')
    return {
        'mode': 'all_or_nothing' if atomic else 'partial',
        'rolled_back': rolled_back,
        'results': reports,
        'counts': {s: sum(r['status'] == s for r in reports) for s in ('accepted', 'duplicate', 'rejected')},
    }
