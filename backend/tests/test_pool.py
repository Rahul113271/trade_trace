"""Pooled connections must never leak one request's identity or state into another."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from app import auth
from app.config import settings
from conftest import AUDITOR, OPERATOR, OUTSIDER
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

pytestmark = pytest.mark.integration
KEY = ec.generate_private_key(ec.SECP256R1())


def headers(user):
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            'sub': str(user),
            'iss': 'https://test.supabase.co/auth/v1',
            'aud': 'authenticated',
            'exp': now + timedelta(minutes=5),
            'iat': now,
            'role': 'authenticated',
        },
        KEY,
        algorithm='ES256',
    )
    return {'Authorization': 'Bearer ' + token}


@pytest.fixture
def pooled(db, monkeypatch):
    monkeypatch.setenv('DATABASE_URL', make_conninfo(db, options='-c role=tt_app'))
    monkeypatch.setenv('SUPABASE_URL', 'https://test.supabase.co')
    monkeypatch.setenv('DB_POOL_MAX', '2')  # smaller than the thread count below on purpose
    settings.cache_clear()
    monkeypatch.setattr(
        auth,
        'key_client',
        lambda: SimpleNamespace(get_signing_key_from_jwt=lambda _: SimpleNamespace(key=KEY.public_key())),
    )
    from app import main

    main.close_pool()
    with TestClient(main.app) as client:
        yield client, main
    main.close_pool()
    settings.cache_clear()


def test_pooled_requests_keep_identities_separate(pooled):
    client, main = pooled
    users = [OPERATOR, OUTSIDER, AUDITOR, OUTSIDER] * 12

    def fetch(user):
        response = client.get('/dashboard', headers=headers(user))
        return user, response.status_code, response.json()

    with ThreadPoolExecutor(8) as executor:
        results = list(executor.map(fetch, users))
    assert main.get_pool() is not None
    for user, status, data in results:
        assert status == 200
        assert data['actor_id'] == str(user)
        assert bool(data['trades']) == (user != OUTSIDER)


def test_pooled_write_limit_and_failed_request_do_not_poison_connection(pooled):
    client, _ = pooled
    bad = client.post(
        '/trades/00000000-0000-0000-0000-000000000000/settle',
        headers=headers(OPERATOR),
        json={'request_id': '00000000-0000-0000-0000-0000000000aa'},
    )
    assert bad.status_code in (403, 404)
    # The next request on a recycled connection must still work and see its own identity.
    ok = client.get('/dashboard', headers=headers(OPERATOR))
    assert ok.status_code == 200 and ok.json()['actor_id'] == str(OPERATOR)
