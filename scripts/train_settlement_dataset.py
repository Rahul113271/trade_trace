"""Offline chronological comparison; never deploys or touches Supabase."""

import csv
import hashlib
import json
import sys
from pathlib import Path

import joblib
import numpy as np
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from app.scoring import evaluate
from generate_settlement_dataset_v2 import parse

# Deliberately matches the three fields currently available to the live worker.
# No IDs, outcomes, future arrival events, or generator audit columns.
FEATURES = ['cash_coverage', 'share_coverage', 'hours_remaining']


def chronological_split(rows):
    rows = sorted(rows, key=lambda r: (r['snapshot_at'], r['trade_id']))
    vstart = rows[int(len(rows) * 0.6)]['snapshot_at']
    tstart = rows[int(len(rows) * 0.8)]['snapshot_at']
    groups = {'train': [], 'validation': [], 'test': []}
    excluded = {'unlabelled': 0, 'outcome_not_known_at_boundary': 0}
    for r in rows:
        if str(r['missed_deadline']) not in ('0', '1'):
            excluded['unlabelled'] += 1
            continue
        known = r['settled_at'] if str(r['missed_deadline']) == '0' else r['settlement_deadline']
        group = 'train' if r['snapshot_at'] < vstart else 'validation' if r['snapshot_at'] < tstart else 'test'
        boundary = vstart if group == 'train' else tstart if group == 'validation' else None
        if boundary and parse(known) >= parse(boundary):
            excluded['outcome_not_known_at_boundary'] += 1
            continue
        groups[group].append(r)
    return groups, excluded


def arrays(rows):
    # Recompute from raw source columns; don't trust precomputed ratios or times.
    x = np.array(
        [
            [
                float(r['buyer_available_cash']) / float(r['total_cash_required']),
                float(r['seller_available_quantity']) / float(r['quantity']),
                (parse(r['settlement_deadline']) - parse(r['snapshot_at'])).total_seconds() / 3600,
            ]
            for r in rows
        ]
    )
    return x, np.array([int(r['missed_deadline']) for r in rows])


def main():
    path = ROOT / 'data/trade_settlement_dataset_v2.csv'
    with path.open(newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    groups, excluded = chronological_split(rows)
    sets = {name: arrays(part) for name, part in groups.items()}
    models = {
        'constant_baseline': DummyClassifier(strategy='prior'),
        'logistic_regression': make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000, random_state=42)),
        'histogram_gradient_boosting': HistGradientBoostingClassifier(
            max_iter=120, max_leaf_nodes=15, l2_regularization=2, random_state=42
        ),
    }
    results = {}
    for name, model in models.items():
        model.fit(*sets['train'])
        results[name] = {
            'validation': evaluate(sets['validation'][1], model.predict_proba(sets['validation'][0])[:, 1])
        }
    # Choose once using validation Brier loss. Test labels never choose the winner.
    winner = min(results, key=lambda name: results[name]['validation']['brier_score'])
    for name, model in models.items():
        results[name]['test'] = evaluate(sets['test'][1], model.predict_proba(sets['test'][0])[:, 1])
    output = ROOT / 'models/settlement-v2-candidate.joblib'
    output.parent.mkdir(exist_ok=True)
    joblib.dump(
        {
            'model': models[winner],
            'features': FEATURES,
            'version': 'settlement-events-v2-candidate',
            'model_type': winner,
            'evaluation': results[winner]['test'],
            'synthetic': True,
        },
        output,
    )
    report = {
        'dataset_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
        'artifact_sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
        'selected_model': winner,
        'selection_rule': 'Lowest validation Brier score; no test-based selection or refit.',
        'features': FEATURES,
        'excluded': excluded,
        'splits': {
            name: {
                'rows': len(part),
                'failures': int(sets[name][1].sum()),
                'first_snapshot': part[0]['snapshot_at'],
                'last_snapshot': part[-1]['snapshot_at'],
            }
            for name, part in groups.items()
        },
        'results': results,
        'deployment_status': 'Offline candidate only. Existing live model and pinned digest unchanged.',
        'limitations': [
            'Synthetic evaluation only; no real-world accuracy claim.',
            'Same simulated counterparties may recur across time splits; not an unseen-counterparty test.',
            'The existing worker assumes logistic explanations and a 48-hour horizon. Candidate needs a compatible inference adapter and tests before deployment.',
        ],
    }
    (ROOT / 'models/settlement-v2-evaluation.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(
        json.dumps(
            {
                'selected_model': winner,
                'splits': report['splits'],
                'excluded': excluded,
                'test_metrics': {
                    n: {k: v for k, v in result['test'].items() if k in ('roc_auc', 'brier_score', 'average_precision')}
                    for n, result in results.items()
                },
            },
            indent=2,
        )
    )


if __name__ == '__main__':
    main()
