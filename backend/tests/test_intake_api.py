import csv
import io
from uuid import uuid4

import psycopg
import pytest
from app.intake import CSV_FIELDS, parse_csv
from conftest import AUDITOR, FUNDER, OPERATOR
from test_api import client, headers  # noqa: F401  (client is a pytest fixture)
from test_creation_api import body, provision


def csv_text(rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=CSV_FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def row(ref='UPSTREAM-1'):
    data = body()
    data.pop('request_id')
    return dict(source='CSV_SIM', external_trade_ref=ref, **data)


@pytest.mark.parametrize('text', ['', 'foo,bar\n1,2', ','.join(CSV_FIELDS) + '\n"unterminated', 'x' * 131073, '\x00'])
def test_csv_rejects_malformed_or_oversized_file(text):
    with pytest.raises(ValueError):
        parse_csv(text)


def test_csv_limit_shape_and_quoted_fields():
    data = row()
    data['label'] = 'Broker, executed "trade"'
    assert parse_csv(csv_text([data]))[0]['trade']['label'] == data['label']
    with pytest.raises(ValueError, match='200'):
        parse_csv(csv_text([data] * 201))
    malformed = ','.join(CSV_FIELDS) + '\nshort,row\n'
    assert parse_csv(malformed)[0]['field'] == 'row'


@pytest.mark.integration
def test_csv_partial_duplicate_invalid_and_existing(client, db):
    provision(db)
    first = row()
    bad = row('BAD')
    bad['price_paise'] = 1
    response = client.post(
        '/trades/import', headers=headers(OPERATOR), json={'csv': csv_text([first, first, bad]), 'atomic': False}
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['counts'] == dict(accepted=1, duplicate=1, rejected=1)
    assert data['results'][2]['row'] == 4 and data['results'][2]['field'] == 'price_paise'
    repeat = client.post('/trades/import', headers=headers(OPERATOR), json={'csv': csv_text([first]), 'atomic': True})
    assert repeat.json()['counts']['duplicate'] == 1
    for actor in (AUDITOR, FUNDER):
        assert client.post('/trades/import', headers=headers(actor), json={'csv': csv_text([first])}).status_code == 403
    assert client.get('/ingestion-log', headers=headers(OPERATOR)).status_code == 200


@pytest.mark.integration
def test_atomic_import_rolls_back_jobs_grants_keys_but_keeps_reports(client, db):
    provision(db)
    first = row()
    bad = row('BAD')
    bad['symbol'] = 'SENSEX'
    result = client.post(
        '/trades/import', headers=headers(OPERATOR), json={'csv': csv_text([first, first, bad]), 'atomic': True}
    ).json()
    assert result['rolled_back'] and result['counts'] == dict(accepted=0, duplicate=0, rejected=3)
    with psycopg.connect(db) as conn:
        for table in ['external_trades', 'trade_intake', 'trade_events', 'creation_requests', 'scoring_jobs']:
            assert conn.execute(f'SELECT count(*) FROM private.{table}').fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM private.ingestion_log WHERE outcome='rejected'").fetchone()[0] == 3
    # The rolled-back reference can now be submitted successfully.
    assert (
        client.post('/trades/import', headers=headers(OPERATOR), json={'csv': csv_text([first])}).json()['counts'][
            'accepted'
        ]
        == 1
    )


@pytest.mark.integration
def test_ingest_endpoint_conflict_and_payload_limits(client, db):
    provision(db)
    item = row()
    src = item.pop('source')
    ref = item.pop('external_trade_ref')
    payload = dict(trades=[dict(source=src, external_trade_ref=ref, trade=item)])
    assert client.post('/trades/ingest', headers=headers(OPERATOR), json=payload).json()['counts']['accepted'] == 1
    item['quantity'] = 11
    result = client.post('/trades/ingest', headers=headers(OPERATOR), json=payload).json()
    assert result['results'][0]['field'] == 'external_trade_ref' and result['counts']['rejected'] == 1
    assert client.post('/trades/ingest', headers=headers(OPERATOR), json={'trades': []}).status_code == 422
    assert client.post('/trades/import', headers=headers(OPERATOR), content=b'x' * 262145).status_code == 413


@pytest.mark.integration
def test_manual_external_reference_and_safe_validation_message(client, db):
    provision(db)
    request = body()
    request['external_trade_ref'] = 'MANUAL-1'
    first = client.post('/trades', headers=headers(OPERATOR), json=request)
    assert first.status_code == 200, first.text
    request['request_id'] = str(uuid4())
    assert client.post('/trades', headers=headers(OPERATOR), json=request).json() == first.json()
    request = body()
    request['price_paise'] = 130000
    error = client.post('/trades', headers=headers(OPERATOR), json=request)
    assert error.status_code == 409 and 'reference band' in error.json()['detail']
