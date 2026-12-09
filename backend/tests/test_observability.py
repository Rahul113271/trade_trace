import json
import logging
from uuid import UUID

import psycopg
from conftest import OPERATOR
from test_api import client, headers  # noqa: F401  (client is a pytest fixture)


def test_request_ids_and_safe_structured_events(client, caplog):
    with caplog.at_level(logging.INFO, logger='tradetrace'):
        response = client.get('/dashboard?secret=do-not-log', headers=headers(OPERATOR))
    rid = response.headers['X-Request-ID']
    UUID(rid)
    events = [json.loads(r.message) for r in caplog.records if r.name == 'tradetrace']
    assert any(e.get('request_id') == rid and e.get('route') == '/dashboard' for e in events)
    assert 'do-not-log' not in caplog.text
    assert headers(OPERATOR)['Authorization'] not in caplog.text


def test_consistent_error_metadata_and_no_validation_input_echo(client):
    missing = client.get('/trades')
    assert missing.json()['error']['request_id'] == missing.headers['X-Request-ID']
    invalid = client.get('/trades?limit=secret-value', headers=headers(OPERATOR))
    assert invalid.status_code == 422 and 'secret-value' not in invalid.text
    assert invalid.json()['error']['code'] == 'invalid_input'


def test_liveness_readiness_and_openapi(client, monkeypatch):
    assert client.get('/health').status_code == 200
    assert client.get('/ready').json() == {'status': 'ready'}
    assert client.get('/docs').status_code == 200
    spec = client.get('/openapi.json').json()
    assert spec['paths']['/trades']['get']['security']

    def fail(*args, **kwargs):
        raise psycopg.OperationalError('secret connection')

    monkeypatch.setattr('app.main.psycopg.connect', fail)
    assert client.get('/health').status_code == 200
    response = client.get('/ready')
    assert response.status_code == 503 and 'secret' not in response.text
