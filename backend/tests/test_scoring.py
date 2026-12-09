import hashlib
import json

import joblib
import numpy as np
import psycopg
import pytest
from app import scoring
from app.seed import TRADE_B
from psycopg.conninfo import make_conninfo
from sklearn.ensemble import HistGradientBoostingClassifier


@pytest.fixture
def tree_artifact():
    rng = np.random.default_rng(5)
    x = rng.uniform([0, 0, 0], [2, 2, 56], size=(200, 3))
    y = ((x[:, 0] < 1) | (x[:, 1] < 1)).astype(int)
    model = HistGradientBoostingClassifier(max_iter=10, random_state=5).fit(x, y)
    return {
        'model': model,
        'model_type': 'histogram_gradient_boosting',
        'features': scoring.FEATURES,
        'version': 'synthetic-test-hgb',
        'max_hours_remaining': 56,
        'training_ranges': {'cash_coverage': [0.3, 1.9]},
    }


def test_tree_explanations_and_range(tree_artifact):
    features = {'cash_coverage': 0.8, 'share_coverage': 1.2, 'hours_remaining': 50}
    probability, details = scoring.predict(tree_artifact, features)
    assert 0 <= probability <= 1
    assert details['resources_sufficient_at_snapshot'] is False
    assert details['explanation_method'] == 'one_feature_reference'
    for factor in details['factors']:
        alternate = dict(features, **{factor['feature']: factor['reference_value']})
        expected = tree_artifact['model'].predict_proba([[alternate[n] for n in scoring.FEATURES]])[0, 1]
        assert factor['risk_difference_percentage_points'] == pytest.approx((probability - expected) * 100)
    _, details = scoring.predict(tree_artifact, dict(features, cash_coverage=0))
    assert details['outside_training_range'] == ['cash_coverage']
    for bad in (57, float('nan'), -1):
        with pytest.raises(ValueError):
            scoring.predict(tree_artifact, dict(features, hours_remaining=bad))


@pytest.mark.integration
def test_tree_worker_persists_explanations_without_posting(db, tmp_path, monkeypatch, tree_artifact):
    path = tmp_path / 'tree.joblib'
    joblib.dump(tree_artifact, path)
    monkeypatch.setenv('MODEL_PATH', str(path))
    monkeypatch.setenv('MODEL_SHA256', hashlib.sha256(path.read_bytes()).hexdigest())
    monkeypatch.setenv('SCORER_DATABASE_URL', make_conninfo(db, options='-c role=tt_scorer'))
    with psycopg.connect(db) as conn:
        before = conn.execute('SELECT count(*) FROM private.entries').fetchone()[0]
    scoring.score()
    with psycopg.connect(db) as conn:
        score = conn.execute('SELECT model_version,features FROM private.scores').fetchone()
        assert score[0] == 'synthetic-test-hgb'
        assert score[1]['explanation_method'] == 'one_feature_reference'
        assert len(score[1]['factors']) == 3
        assert conn.execute('SELECT count(*) FROM private.entries').fetchone()[0] == before
        assert conn.execute('SELECT status FROM private.trades WHERE id=%s', (TRADE_B,)).fetchone()[0] == 'open'


def test_training_and_tamper_rejection(tmp_path, monkeypatch):
    path = tmp_path / 'model.joblib'
    monkeypatch.setenv('MODEL_PATH', str(path))
    scoring.train()
    manifest = json.loads(path.with_suffix('.json').read_text())
    assert manifest['held_out_auc'] > 0.8
    assert manifest['sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setenv('MODEL_SHA256', '0' * 64)
    with pytest.raises(RuntimeError, match='digest mismatch'):
        scoring.score()


@pytest.mark.integration
def test_score_snapshot_before_deadline(db, tmp_path, monkeypatch):
    path = tmp_path / 'model.joblib'
    monkeypatch.setenv('MODEL_PATH', str(path))
    scoring.train()
    monkeypatch.setenv('MODEL_SHA256', hashlib.sha256(path.read_bytes()).hexdigest())
    monkeypatch.setenv('SCORER_DATABASE_URL', make_conninfo(db, options='-c role=tt_scorer'))
    scoring.score()
    with psycopg.connect(db) as conn:
        assert (
            conn.execute(
                'SELECT count(*) FROM private.scores s JOIN private.trades t ON t.id=s.trade_id WHERE s.snapshot_at<t.deadline'
            ).fetchone()[0]
            == 1
        )
        conn.execute("UPDATE private.trades SET deadline=clock_timestamp()-interval '1 minute' WHERE id=%s", (TRADE_B,))
    scoring.score()
    with psycopg.connect(db) as conn:
        assert conn.execute('SELECT count(*) FROM private.scores').fetchone()[0] == 1
