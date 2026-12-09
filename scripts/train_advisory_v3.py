"""Six-feature synthetic model; chronological calibration and untouched test split."""

import csv
import hashlib
import json
import sys
from pathlib import Path

import joblib
import matplotlib
import numpy as np

matplotlib.use('Agg')
import matplotlib.pyplot as plt
from sklearn.calibration import CalibratedClassifierCV, calibration_curve
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.frozen import FrozenEstimator
from sklearn.inspection import permutation_importance

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from app.drift import check_drift, reference_profile
from app.scoring import FEATURES_V3, WARNING, evaluate
from generate_settlement_dataset_v2 import parse
from train_settlement_dataset import arrays, chronological_split


def six_features(rows):
    base, y = arrays(rows)
    extra = np.array(
        [
            [
                (float(r['buyer_prior_late_rate']) + float(r['seller_prior_late_rate'])) / 2,
                np.log1p(float(r['total_cash_required'])),
                parse(r['snapshot_at']).hour,
            ]
            for r in rows
        ]
    )
    return np.column_stack([base, extra]), y


def main():
    dataset = ROOT / 'data/trade_settlement_dataset_v2.csv'
    with dataset.open(newline='', encoding='utf-8') as f:
        groups, excluded = chronological_split(list(csv.DictReader(f)))
    sets = {name: six_features(rows) for name, rows in groups.items()}
    base = HistGradientBoostingClassifier(max_iter=120, max_leaf_nodes=15, l2_regularization=2, random_state=42)
    base.fit(*sets['train'])
    # Fit the sigmoid only on later validation data. Test data never fits/selects it.
    model = CalibratedClassifierCV(FrozenEstimator(base), method='sigmoid')
    model.fit(*sets['validation'])
    x, y = sets['test']
    raw = base.predict_proba(x)[:, 1]
    calibrated = model.predict_proba(x)[:, 1]
    metrics = evaluate(y, calibrated)
    importance = permutation_importance(model, x, y, scoring='neg_brier_score', n_repeats=10, random_state=42)
    profile = reference_profile(sets['train'][0], FEATURES_V3)
    artifact = {
        'model': model,
        'features': FEATURES_V3,
        'version': 'synthetic-settlement-hgb-v3',
        'model_type': 'calibrated_histogram_gradient_boosting',
        'synthetic': True,
        'max_hours_remaining': 56,
        'evaluation': metrics,
        'drift_reference': profile,
        'training_ranges': {
            n: [float(sets['train'][0][:, i].min()), float(sets['train'][0][:, i].max())]
            for i, n in enumerate(FEATURES_V3)
        },
    }
    path = ROOT / 'models/settlement-hgb-v3.joblib'
    path.parent.mkdir(exist_ok=True)
    joblib.dump(artifact, path)
    output = ROOT / 'docs/model'
    output.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.6))
    for label, p in [('Raw HGB', raw), ('Sigmoid calibrated', calibrated)]:
        observed, predicted = calibration_curve(y, p, n_bins=10, strategy='quantile')
        axes[0].plot(predicted, observed, 'o-', label=label)
    axes[0].plot([0, 1], [0, 1], '--', color='gray', label='Ideal')
    axes[0].set(
        xlabel='Mean predicted probability',
        ylabel='Observed synthetic deadline-miss rate',
        title='Calibration: chronological synthetic test set',
    )
    axes[0].legend()
    order = np.argsort(importance.importances_mean)
    axes[1].barh(
        np.array(FEATURES_V3)[order], importance.importances_mean[order], xerr=importance.importances_std[order]
    )
    axes[1].set(xlabel='Increase in Brier loss after shuffling', title='Permutation importance: 10 repeats')
    fig.suptitle('TradeTrace — synthetic-only diagnostics; no real-world accuracy claim')
    fig.tight_layout()
    fig.savefig(output / 'diagnostics.png', dpi=150)
    plt.close(fig)
    report = {
        'version': artifact['version'],
        'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
        'dataset_sha256': hashlib.sha256(dataset.read_bytes()).hexdigest(),
        'features': FEATURES_V3,
        'splits': {n: len(rows) for n, rows in groups.items()},
        'excluded': excluded,
        'raw_test': evaluate(y, raw),
        'calibrated_test': metrics,
        'importance': {
            n: {
                'mean_brier_increase': float(importance.importances_mean[i]),
                'std': float(importance.importances_std[i]),
            }
            for i, n in enumerate(FEATURES_V3)
        },
        'test_drift': check_drift(x, FEATURES_V3, profile),
        'warning': WARNING,
        'protocol': 'Fixed HGB trained on train; sigmoid fitted on validation; test only reports metrics/importance. No test-based selection.',
        'deployment': 'Candidate prepared. Existing .env artifact selection is unchanged.',
    }
    (output / 'evaluation.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    path.with_suffix('.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(
        json.dumps(
            {
                'version': report['version'],
                'splits': report['splits'],
                'roc_auc': metrics['roc_auc'],
                'brier': metrics['brier_score'],
            }
        )
    )


if __name__ == '__main__':
    main()
