"""Offline training and a separately credentialed, one-shot scoring worker."""

import hashlib
import json
import os
import sys
from pathlib import Path

import joblib
import numpy as np
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, confusion_matrix, log_loss, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

FEATURES = ['cash_coverage', 'share_coverage', 'hours_remaining']
FEATURES_V3 = FEATURES + ['counterparty_late_rate', 'log_trade_value', 'snapshot_hour_utc']
VERSION = 'simulated-logistic-v2'
WARNING = 'Synthetic labels only; not validated on real settlement outcomes. Advisory, not settlement authorization.'


def evaluate(y, probabilities):
    """Keep probability quality separate from ranking and a fixed demo threshold."""
    bins = []
    for low in np.arange(0, 1, 0.2):
        selected = (probabilities >= low) & (probabilities < low + 0.2 if low < 0.79 else probabilities <= 1)
        if selected.any():
            bins.append(
                {
                    'lower': round(float(low), 1),
                    'count': int(selected.sum()),
                    'mean_prediction': float(probabilities[selected].mean()),
                    'observed_failure_rate': float(y[selected].mean()),
                }
            )
    return {
        'roc_auc': float(roc_auc_score(y, probabilities)),
        'average_precision': float(average_precision_score(y, probabilities)),
        'brier_score': float(brier_score_loss(y, probabilities)),
        'log_loss': float(log_loss(y, probabilities)),
        'threshold': 0.5,
        'confusion_matrix_tn_fp_fn_tp': confusion_matrix(y, probabilities >= 0.5).ravel().tolist(),
        'reliability_bins': bins,
    }


def predict(artifact, features):
    names = artifact.get('features', FEATURES)
    if names not in (FEATURES, FEATURES_V3):
        raise ValueError('Unsupported feature contract')
    values = np.array([[float(features[name]) for name in names]])
    if not np.isfinite(values).all() or (values < 0).any() or (values[0, :2] > 2).any():
        raise ValueError('Invalid feature snapshot')
    horizon = artifact.get('max_hours_remaining', 48)
    if values[0, 2] > horizon:
        raise ValueError('Snapshot outside the supported model horizon')
    if names == FEATURES_V3 and (values[0, 3] > 1 or values[0, 5] >= 24):
        raise ValueError('Invalid history or hour')
    model = artifact['model']
    probability = float(model.predict_proba(values)[0, 1])
    details = {name: float(values[0, i]) for i, name in enumerate(names)}
    if artifact.get('model_type') in ('histogram_gradient_boosting', 'calibrated_histogram_gradient_boosting'):
        # One-feature substitutions, not additive attribution or causal effects.
        references = [1.0, 1.0, 24.0, 0.1, float(np.log1p(10000)), 12.0][: len(names)]
        variants = np.repeat(values, len(names), axis=0)
        for i, reference in enumerate(references):
            variants[i, i] = reference
        alternatives = model.predict_proba(variants)[:, 1]
        details['explanation_method'] = 'one_feature_reference'
        details['factors'] = [
            {
                'feature': name,
                'reference_value': references[i],
                'risk_difference_percentage_points': float((probability - alternatives[i]) * 100),
                'direction': 'raises'
                if probability > alternatives[i]
                else 'lowers'
                if probability < alternatives[i]
                else 'does not change',
            }
            for i, name in enumerate(names)
        ]
        ranges = artifact.get('training_ranges', {})
        details['outside_training_range'] = [
            name
            for i, name in enumerate(names)
            if name in ranges and not ranges[name][0] <= values[0, i] <= ranges[name][1]
        ]
    else:
        # Exact additive contributions to log odds relative to the training mean.
        contributions = model[0].transform(values)[0] * model[1].coef_[0]
        details['factors'] = sorted(
            [
                {
                    'feature': name,
                    'value': float(values[0, i]),
                    'log_odds_contribution': float(contributions[i]),
                    'direction': 'raises' if contributions[i] > 0 else 'lowers',
                }
                for i, name in enumerate(FEATURES)
            ],
            key=lambda f: abs(f['log_odds_contribution']),
            reverse=True,
        )
        details['baseline_log_odds'] = float(model[1].intercept_[0])
    details.update(
        {
            'explanation_version': 2,
            'resources_sufficient_at_snapshot': bool(values[0, 0] >= 1 and values[0, 1] >= 1),
            'warning': WARNING,
            'evaluation': artifact.get('evaluation'),
        }
    )
    return probability, details


def train():
    rng = np.random.default_rng(42)
    x = np.column_stack([rng.uniform(0, 2, 4000), rng.uniform(0, 2, 4000), rng.uniform(0, 48, 4000)])
    risk = 1 / (1 + np.exp(-(5 * (1 - x[:, 0]) + 5 * (1 - x[:, 1]) - 0.035 * x[:, 2])))
    y = rng.binomial(1, risk)
    x_train, x_test, y_train, y_test = train_test_split(x, y, test_size=0.25, random_state=42, stratify=y)
    model = make_pipeline(StandardScaler(), LogisticRegression(random_state=42))
    model.fit(x_train, y_train)
    path = Path(os.getenv('MODEL_PATH', 'models/trade-risk.joblib'))
    path.parent.mkdir(parents=True, exist_ok=True)
    evaluation = evaluate(y_test, model.predict_proba(x_test)[:, 1])
    baseline = evaluate(y_test, np.full(len(y_test), float(y_train.mean())))
    artifact = {'model': model, 'features': FEATURES, 'version': VERSION, 'evaluation': evaluation}
    joblib.dump(artifact, path)
    manifest = {
        'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
        'version': artifact['version'],
        'held_out_auc': evaluation['roc_auc'],
        'evaluation': evaluation,
        'constant_baseline': baseline,
        'training_rows': len(y_train),
        'test_rows': len(y_test),
        'seed': 42,
        'split': 'Stratified random 75/25; one independent synthetic row per trade. Scaler fitted on training rows only.',
        'label_generation': 'Bernoulli(sigmoid(5*(1-cash_coverage)+5*(1-share_coverage)-0.035*hours_remaining)). Assumed scenario probabilities, not observed deadline outcomes.',
        'feature_ranges': {'cash_coverage': [0, 2], 'share_coverage': [0, 2], 'hours_remaining': [0, 48]},
        'warning': WARNING,
    }
    path.with_suffix('.json').write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))


def score():
    path = Path(os.environ['MODEL_PATH'])
    digest = os.environ['MODEL_SHA256']
    if len(digest) != 64 or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise RuntimeError('Trusted model digest mismatch')
    # joblib can execute code. Only a reviewed artifact with a deployment-pinned hash is loaded.
    artifact = joblib.load(path)
    if artifact['features'] not in (FEATURES, FEATURES_V3):
        raise RuntimeError('Model feature contract mismatch')
    with psycopg.connect(os.environ['SCORER_DATABASE_URL'], row_factory=dict_row) as conn:
        if not conn.execute('SELECT pg_try_advisory_xact_lock(742019362) AS locked').fetchone()['locked']:
            print('Scoring already running; skipped overlapping invocation')
            return
        snapshots = conn.execute('SELECT * FROM private.unscored_snapshots(%s)', (artifact['version'],)).fetchall()
        if artifact.get('drift_reference'):
            from .drift import check_drift

            x = np.array([[float(s[n]) for n in artifact['features']] for s in snapshots])
            print(
                json.dumps(
                    {
                        'event': 'scoring_drift',
                        'report': check_drift(x, artifact['features'], artifact['drift_reference']),
                    }
                )
            )
        saved = 0
        skipped = 0
        for s in snapshots:
            features = {name: s[name] for name in artifact['features']}
            try:
                probability, details = predict(artifact, features)
            except ValueError:
                skipped += 1
                continue
            conn.execute(
                'SELECT private.save_score(%s,%s,%s,%s,%s)',
                (s['trade_id'], probability, artifact['version'], s['snapshot_at'], Jsonb(details)),
            )
            saved += 1
    print(f'Saved {saved} scores; skipped {skipped} snapshots outside the model input contract')


if __name__ == '__main__':
    {'train': train, 'score': score}[sys.argv[1]]()
