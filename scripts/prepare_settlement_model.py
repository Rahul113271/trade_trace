"""Prepare a versioned deployment artifact from the evaluated trusted candidate."""

import csv
import hashlib
import json
from pathlib import Path

import joblib
from train_settlement_dataset import FEATURES, arrays, chronological_split

ROOT = Path(__file__).resolve().parents[1]


def main():
    candidate = ROOT / 'models/settlement-v2-candidate.joblib'
    report = json.loads((ROOT / 'models/settlement-v2-evaluation.json').read_text())
    dataset = ROOT / 'data/trade_settlement_dataset_v2.csv'
    if hashlib.sha256(candidate.read_bytes()).hexdigest() != report['artifact_sha256']:
        raise RuntimeError('Candidate digest mismatch')
    if hashlib.sha256(dataset.read_bytes()).hexdigest() != report['dataset_sha256']:
        raise RuntimeError('Dataset digest mismatch')
    artifact = joblib.load(candidate)
    if artifact['features'] != FEATURES or artifact['model_type'] != 'histogram_gradient_boosting':
        raise RuntimeError('Unexpected selected model contract')
    with dataset.open(newline='', encoding='utf-8') as handle:
        groups, _ = chronological_split(list(csv.DictReader(handle)))
    x, _ = arrays(groups['train'])
    artifact.update(
        version='synthetic-settlement-hgb-v2',
        max_hours_remaining=56,
        training_ranges={name: [float(x[:, i].min()), float(x[:, i].max())] for i, name in enumerate(FEATURES)},
    )
    path = ROOT / 'models/settlement-hgb-v2.joblib'
    joblib.dump(artifact, path)
    manifest = {
        'version': artifact['version'],
        'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
        'source_candidate_sha256': report['artifact_sha256'],
        'dataset_sha256': report['dataset_sha256'],
        'max_hours_remaining': 56,
        'training_ranges': artifact['training_ranges'],
        'evaluation': artifact['evaluation'],
        'synthetic': True,
    }
    path.with_suffix('.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print('Prepared ' + manifest['version'])


if __name__ == '__main__':
    main()
