import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from app.jobs import process_jobs
from app.seed import BUYER, SELLER
from conftest import AUDITOR, FUNDER, OPERATOR, OUTSIDER
from psycopg.conninfo import make_conninfo
from test_api import client, headers  # noqa: F401  (client is a pytest fixture)

pytestmark = pytest.mark.integration


def body():
    return dict(
        request_id=str(uuid4()),
        label='Trade E',
        buyer=str(BUYER),
        seller=str(SELLER),
        symbol='INFY',
        quantity=10,
        price_paise=100000,
        deadline=(datetime.now(UTC) + timedelta(hours=24)).isoformat(),
    )


def provision(db):
    with psycopg.connect(db) as conn:
        conn.execute('INSERT INTO private.creation_scopes VALUES(%s,%s,%s)', (OPERATOR, BUYER, SELLER))


def worker_env(db, monkeypatch):
    path = Path(__file__).parents[2] / 'models/settlement-hgb-v3.joblib'
    monkeypatch.setenv('SCORER_DATABASE_URL', make_conninfo(db, options='-c role=tt_scorer'))
    monkeypatch.setenv('MODEL_PATH', str(path))
    monkeypatch.setenv('MODEL_SHA256', hashlib.sha256(path.read_bytes()).hexdigest())


def test_create_score_fund_settle_reconcile(client, db, monkeypatch):
    provision(db)
    assert 'INFY' in client.get('/trade-options', headers=headers(OPERATOR)).json()['pairs'][0]['symbols']
    request = body()
    first = client.post('/trades', headers=headers(OPERATOR), json=request)
    assert first.status_code == 200
    assert client.post('/trades', headers=headers(OPERATOR), json=request).json() == first.json()
    tid = first.json()['trade_id']
    worker_env(db, monkeypatch)
    assert process_jobs() == 1
    assert process_jobs() == 0
    timeline = client.get(f'/trades/{tid}/timeline', headers=headers(AUDITOR)).json()
    assert timeline['scoring']['status'] == 'scored' and len(timeline['scores']) == 1
    assert (
        client.post(f'/trades/{tid}/validate', headers=headers(OPERATOR), json={'request_id': str(uuid4())}).status_code
        == 200
    )
    assert (
        client.post(f'/trades/{tid}/settle', headers=headers(OPERATOR), json={'request_id': str(uuid4())}).json()[
            'status'
        ]
        == 'insufficient_resources'
    )
    assert (
        client.post(
            f'/accounts/{BUYER}/top-ups',
            headers=headers(FUNDER),
            json={'request_id': str(uuid4()), 'amount_paise': 200000},
        ).status_code
        == 200
    )
    assert (
        client.post(f'/trades/{tid}/validate', headers=headers(OPERATOR), json={'request_id': str(uuid4())}).status_code
        == 200
    )
    result = client.post(f'/trades/{tid}/settle', headers=headers(OPERATOR), json={'request_id': str(uuid4())}).json()
    assert result['status'] == 'settled'
    assert (
        client.post(f'/trades/{tid}/score', headers=headers(OPERATOR), json={'request_id': str(uuid4())}).status_code
        == 409
    )
    report = client.get('/reconciliation', headers=headers(AUDITOR)).json()
    assert all(b['matches'] for b in report['balances'])
    batch = next(b for b in report['batches'] if b['id'] == result['batch_id'])
    assert batch['cash_entries'] == batch['securities_entries'] == 2 and batch['balanced']


def test_creation_api_denials_and_validation(client, db):
    provision(db)
    for actor in (AUDITOR, FUNDER, OUTSIDER):
        assert client.post('/trades', headers=headers(actor), json=body()).status_code == 403
    invalid = body()
    invalid['quantity'] = 1.5
    assert client.post('/trades', headers=headers(OPERATOR), json=invalid).status_code == 422
    invalid = body()
    invalid['deadline'] = '2027-01-01T12:00:00'
    assert client.post('/trades', headers=headers(OPERATOR), json=invalid).status_code == 422


def test_model_unavailable_is_retryable_and_settlement_independent(client, db, monkeypatch):
    provision(db)
    tid = client.post('/trades', headers=headers(OPERATOR), json=body()).json()['trade_id']
    worker_env(db, monkeypatch)
    monkeypatch.setenv('MODEL_SHA256', '0' * 64)
    assert process_jobs() == 1
    assert client.get(f'/trades/{tid}/timeline', headers=headers(OPERATOR)).json()['scoring']['status'] == 'unavailable'
    assert (
        client.post(f'/trades/{tid}/score', headers=headers(AUDITOR), json={'request_id': str(uuid4())}).status_code
        == 403
    )
    assert (
        client.post(f'/trades/{tid}/validate', headers=headers(OPERATOR), json={'request_id': str(uuid4())}).status_code
        == 200
    )
    assert (
        client.post(f'/trades/{tid}/settle', headers=headers(OPERATOR), json={'request_id': str(uuid4())}).json()[
            'status'
        ]
        == 'insufficient_resources'
    )
    assert (
        client.post(f'/trades/{tid}/score', headers=headers(OPERATOR), json={'request_id': str(uuid4())}).status_code
        == 200
    )
    worker_env(db, monkeypatch)
    assert process_jobs() == 1
    assert client.get(f'/trades/{tid}/timeline', headers=headers(OPERATOR)).json()['scoring']['status'] == 'scored'
