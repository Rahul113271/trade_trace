import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import jwt
import psycopg
import pytest
from app import auth
from app.config import settings
from app.seed import BUYER, TRADE_B
from conftest import AUDITOR, FUNDER, OPERATOR, OUTSIDER
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

pytestmark = pytest.mark.integration
KEY = ec.generate_private_key(ec.SECP256R1())


def headers(user):
    token = jwt.encode(
        {
            'sub': str(user),
            'iss': 'https://test.supabase.co/auth/v1',
            'aud': 'authenticated',
            'exp': datetime.now(UTC) + timedelta(minutes=5),
            'iat': datetime.now(UTC),
            'role': 'authenticated',
        },
        KEY,
        algorithm='ES256',
    )
    return {'Authorization': 'Bearer ' + token}


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv('DATABASE_URL', make_conninfo(db, options='-c role=tt_app'))
    monkeypatch.setenv('SUPABASE_URL', 'https://test.supabase.co')
    settings.cache_clear()
    monkeypatch.setattr(
        auth,
        'key_client',
        lambda: SimpleNamespace(get_signing_key_from_jwt=lambda _: SimpleNamespace(key=KEY.public_key())),
    )
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
    settings.cache_clear()


def test_http_authorization_and_input_limits(client):
    assert client.get('/trades').status_code == 401
    assert client.get('/trades', headers={'Authorization': 'Bearer invalid'}).status_code == 401
    assert client.get('/trades', headers=headers(OUTSIDER)).json() == []
    assert client.get(f'/trades/{TRADE_B}/timeline', headers=headers(OUTSIDER)).status_code == 403
    assert (
        client.post(
            f'/trades/{TRADE_B}/settle', headers=headers(AUDITOR), json={'request_id': str(uuid4())}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f'/accounts/{BUYER}/top-ups',
            headers=headers(OPERATOR),
            json={'request_id': str(uuid4()), 'amount_paise': 200000},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f'/accounts/{BUYER}/top-ups',
            headers=headers(FUNDER),
            json={'request_id': str(uuid4()), 'amount_paise': 1.5},
        ).status_code
        == 422
    )
    assert client.get('/trades?limit=100000', headers=headers(OPERATOR)).status_code == 422
    assert client.post(f'/trades/{TRADE_B}/settle', headers=headers(OPERATOR), content=b'x' * 4097).status_code == 413


@pytest.mark.parametrize(
    'user,settle,fund,read',
    [
        (OPERATOR, True, False, True),
        (FUNDER, False, True, True),
        (AUDITOR, False, False, True),
        (OUTSIDER, False, False, False),
    ],
)
def test_dashboard_capabilities_and_scope(client, user, settle, fund, read):
    response = client.get('/dashboard', headers=headers(user))
    assert response.status_code == 200
    data = response.json()
    assert data['actor_id'] == str(user)
    assert data['capabilities'] == dict(can_settle=settle, can_fund=fund, can_read=read)
    assert bool(data['trades']) == read
    assert any(a['can_fund'] for a in data['accounts']) == fund
    # Capability detection must not depend on which page happens to be visible.
    last = client.get('/dashboard?offset=999', headers=headers(user)).json()
    assert last['capabilities'] == data['capabilities']
    assert last['trades'] == []


def test_dashboard_connection_retry_and_safe_failure(client, monkeypatch):
    from app import main

    real = main.psycopg.connect
    calls = []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise psycopg.OperationalError('simulated connection timeout')
        return real(*args, **kwargs)

    monkeypatch.setattr(main.psycopg, 'connect', flaky)
    assert client.get('/dashboard', headers=headers(FUNDER)).status_code == 200
    assert len(calls) == 2

    def unavailable(*args, **kwargs):
        raise psycopg.OperationalError('secret connection details')

    monkeypatch.setattr(main.psycopg, 'connect', unavailable)
    response = client.get('/dashboard', headers=headers(AUDITOR))
    assert response.status_code == 503
    assert 'refresh' in response.json()['detail']
    assert 'request ID' not in response.text and 'secret' not in response.text


def test_full_demo_over_http(client):
    result = client.post(f'/trades/{TRADE_B}/settle', headers=headers(OPERATOR), json={'request_id': str(uuid4())})
    assert result.status_code == 200 and result.json()['cash_shortfall_paise'] == 200000
    funding = client.post(
        f'/accounts/{BUYER}/top-ups', headers=headers(FUNDER), json={'request_id': str(uuid4()), 'amount_paise': 200000}
    )
    assert funding.status_code == 200
    request = {'request_id': str(uuid4())}
    first = client.post(f'/trades/{TRADE_B}/settle', headers=headers(OPERATOR), json=request)
    assert first.status_code == 200 and first.json()['status'] == 'settled'
    assert client.post(f'/trades/{TRADE_B}/settle', headers=headers(OPERATOR), json=request).json() == first.json()
    report = client.get('/reconciliation', headers=headers(AUDITOR)).json()
    assert all(row['matches'] for row in report['balances'])
    batch = next(row for row in report['batches'] if row['kind'] == 'settlement')
    assert batch['cash_entries'] == batch['securities_entries'] == 2 and batch['balanced']


def test_safe_errors_and_logs(client, db, caplog):
    with psycopg.connect(db) as conn:
        conn.execute("""CREATE FUNCTION private.reject_post() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'secret-connection-password'; END $$""")
        conn.execute(
            'CREATE TRIGGER reject_post BEFORE INSERT ON private.batches FOR EACH ROW EXECUTE FUNCTION private.reject_post()'
        )
    auth_header = headers(FUNDER)
    with caplog.at_level(logging.WARNING, logger='tradetrace'):
        result = client.post(
            f'/accounts/{BUYER}/top-ups', headers=auth_header, json={'request_id': str(uuid4()), 'amount_paise': 200000}
        )
    assert result.status_code == 503
    assert 'secret-connection-password' not in result.text + caplog.text
    assert auth_header['Authorization'] not in caplog.text


def test_http_rate_limit(client):
    for _ in range(30):
        client.post(f'/trades/{TRADE_B}/settle', headers=headers(AUDITOR), json={'request_id': str(uuid4())})
    response = client.post(f'/trades/{TRADE_B}/settle', headers=headers(AUDITOR), json={'request_id': str(uuid4())})
    assert response.status_code == 429 and response.headers['Retry-After'] == '60'


def test_cors_rejects_unknown_origin(client):
    response = client.options(
        '/trades', headers={'Origin': 'https://untrusted.example', 'Access-Control-Request-Method': 'GET'}
    )
    assert response.status_code == 400
    assert 'access-control-allow-origin' not in response.headers
