import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from app import auth
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

os.environ.setdefault('DATABASE_URL', 'postgresql://unused/unused')
os.environ.setdefault('SUPABASE_URL', 'https://test.supabase.co')
KEY = ec.generate_private_key(ec.SECP256R1())


@pytest.fixture
def claims(monkeypatch):
    auth.settings.cache_clear()
    monkeypatch.setattr(
        auth,
        'key_client',
        lambda: SimpleNamespace(get_signing_key_from_jwt=lambda _: SimpleNamespace(key=KEY.public_key())),
    )
    return {
        'sub': str(uuid4()),
        'iss': 'https://test.supabase.co/auth/v1',
        'aud': 'authenticated',
        'exp': datetime.now(UTC) + timedelta(minutes=5),
        'iat': datetime.now(UTC),
        'role': 'authenticated',
    }


def credentials(claims, key=KEY, algorithm='ES256'):
    return HTTPAuthorizationCredentials(scheme='Bearer', credentials=jwt.encode(claims, key, algorithm=algorithm))


def test_valid_token(claims):
    assert str(auth.actor(credentials(claims))) == claims['sub']


@pytest.mark.parametrize('field', ['iat', 'nbf'])
def test_small_clock_skew_is_tolerated(claims, field):
    claims[field] = datetime.now(UTC) + timedelta(seconds=10)
    assert str(auth.actor(credentials(claims))) == claims['sub']


@pytest.mark.parametrize('field', ['iat', 'nbf'])
def test_large_future_timestamp_rejected(claims, field):
    claims[field] = datetime.now(UTC) + timedelta(seconds=120)
    with pytest.raises(HTTPException) as result:
        auth.actor(credentials(claims))
    assert result.value.status_code == 401


def test_expiration_beyond_clock_allowance_rejected(claims):
    claims['iat'] = datetime.now(UTC) - timedelta(minutes=5)
    claims['exp'] = datetime.now(UTC) - timedelta(seconds=60)
    with pytest.raises(HTTPException) as result:
        auth.actor(credentials(claims))
    assert result.value.status_code == 401


@pytest.mark.parametrize(
    'field,value',
    [
        ('iss', 'https://evil.test/auth/v1'),
        ('aud', 'other'),
        ('exp', 1),
        ('sub', 'not-a-uuid'),
        ('role', 'service_role'),
        ('is_anonymous', True),
    ],
)
def test_invalid_claims(claims, field, value):
    claims[field] = value
    with pytest.raises(HTTPException) as result:
        auth.actor(credentials(claims))
    assert result.value.status_code == 401


def test_invalid_signature(claims):
    with pytest.raises(HTTPException):
        auth.actor(credentials(claims, ec.generate_private_key(ec.SECP256R1())))


def test_algorithm_confusion(claims):
    with pytest.raises(HTTPException):
        auth.actor(credentials(claims, 'untrusted-secret', 'HS256'))


def test_missing_token():
    with pytest.raises(HTTPException):
        auth.actor(None)
