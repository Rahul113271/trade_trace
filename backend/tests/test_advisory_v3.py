import math
import sys
from pathlib import Path
from uuid import uuid4

import numpy as np
import psycopg
import pytest
from app import scoring
from app.drift import check_drift, reference_profile
from app.seed import BUYER, TRADE_B
from conftest import FUNDER, OPERATOR, call

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
from train_advisory_v3 import six_features


def test_drift_detects_distribution_shift_and_requires_sample():
    x = np.linspace(0, 1, 1000).reshape(-1, 1)
    profile = reference_profile(x, ['coverage'])
    assert check_drift(x, ['coverage'], profile)['status'] == 'ok'
    assert check_drift(x + 10, ['coverage'], profile)['status'] == 'alert'
    assert check_drift(x[:5], ['coverage'], profile)['status'] == 'insufficient_sample'


def test_new_features_use_snapshot_columns_only():
    row = {
        'buyer_available_cash': '8000',
        'total_cash_required': '10000',
        'seller_available_quantity': '20',
        'quantity': '10',
        'settlement_deadline': '2026-12-02T12:00:00Z',
        'snapshot_at': '2026-12-01T12:00:00Z',
        'buyer_prior_late_rate': '.1',
        'seller_prior_late_rate': '.3',
        'missed_deadline': '1',
    }
    x, _ = six_features([row])
    np.testing.assert_allclose(x, [[0.8, 2, 24, 0.2, math.log1p(10000), 12]])
    changed = dict(row, missed_deadline='0', settled_at='2099-01-01T00:00:00Z')
    np.testing.assert_array_equal(six_features([changed])[0], x)


@pytest.mark.integration
def test_live_features_and_worker_dedup(db, tmp_path, monkeypatch):
    with psycopg.connect(db) as conn:
        conn.execute('SET LOCAL ROLE tt_scorer')
        row = conn.execute(
            'SELECT counterparty_late_rate,log_trade_value,snapshot_hour_utc FROM private.feature_snapshot'
        ).fetchone()
        assert row[0] == pytest.approx(0.1) and row[1] == pytest.approx(math.log1p(10000)) and 0 <= row[2] < 24
    with psycopg.connect(db) as conn:
        for interval in ('-1 day', '1 day'):
            conn.execute(
                "INSERT INTO private.trades(id,label,buyer,seller,symbol,quantity,price_paise,deadline) SELECT %s,'History test',buyer,seller,symbol,quantity,price_paise,now()+%s::interval FROM private.trades WHERE id=%s",
                (uuid4(), interval, TRADE_B),
            )
        conn.execute('SET LOCAL ROLE tt_scorer')
        assert conn.execute(
            'SELECT counterparty_late_rate FROM private.feature_snapshot WHERE trade_id=%s', (TRADE_B,)
        ).fetchone()[0] == pytest.approx(0.25)
    # Legacy three-feature artifact remains supported after the SQL feature extension.
    import hashlib

    from psycopg.conninfo import make_conninfo

    path = tmp_path / 'legacy.joblib'
    monkeypatch.setenv('MODEL_PATH', str(path))
    scoring.train()
    monkeypatch.setenv('MODEL_SHA256', hashlib.sha256(path.read_bytes()).hexdigest())
    monkeypatch.setenv('SCORER_DATABASE_URL', make_conninfo(db, options='-c role=tt_scorer'))
    scoring.score()
    scoring.score()
    with psycopg.connect(db) as conn:
        assert conn.execute('SELECT count(*) FROM private.scores WHERE trade_id=%s', (TRADE_B,)).fetchone()[0] == 1
    call(db, FUNDER, 'SELECT private.top_up(%s,200000,%s)', (BUYER, uuid4()))
    assert call(db, OPERATOR, 'SELECT private.settle(%s,%s)', (TRADE_B, uuid4()))['status'] == 'settled'


def test_release_artifact_six_features_and_hash():
    import hashlib
    import json

    import joblib

    root = Path(__file__).resolve().parents[2]
    path = root / 'models/settlement-hgb-v3.joblib'
    manifest = json.loads((root / 'docs/model/evaluation.json').read_text())
    assert hashlib.sha256(path.read_bytes()).hexdigest() == manifest['sha256']
    artifact = joblib.load(path)
    features = dict(zip(scoring.FEATURES_V3, [0.8, 2, 24, 0.1, math.log1p(10000), 12]))
    probability, details = scoring.predict(artifact, features)
    assert 0 <= probability <= 1 and len(details['factors']) == 6
    with pytest.raises(ValueError):
        scoring.predict(artifact, dict(features, snapshot_hour_utc=24))
