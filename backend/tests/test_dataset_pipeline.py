"""Tests independent of hosted databases and credentials."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
from generate_settlement_dataset_v2 import generate_dataset, parse, validate_dataset
from train_settlement_dataset import FEATURES, chronological_split


@pytest.fixture(scope='module')
def sample():
    return generate_dataset(800, 17)


def test_physical_and_timestamp_invariants(sample):
    rows, audit = sample
    validate_dataset(rows, audit)
    assert {r['missed_deadline'] for r in rows} >= {0, 1, ''}
    assert any(r['buyer_available_cash'] < r['total_cash_required'] and r['final_status'] == 'settled' for r in rows)


def test_invalid_snapshot_is_rejected(sample):
    rows, audit = sample
    broken = dict(rows[0], snapshot_at='2027-01-01T00:00:00Z')
    with pytest.raises(AssertionError):
        validate_dataset([broken], audit)


def test_settlement_without_resources_is_rejected(sample):
    rows, audit = sample
    row = next(r for r in rows if r['final_status'] == 'settled')
    broken = [dict(a, cash_at_ready=0) if a['trade_id'] == row['trade_id'] else a for a in audit]
    with pytest.raises(AssertionError):
        validate_dataset([row], broken)


def test_history_matches_independent_causal_calculation(sample):
    rows, _ = sample
    for r in rows[::11]:
        for side in ('buyer', 'seller'):
            prior = []
            for p in rows:
                if p[side + '_id'] != r[side + '_id'] or p['missed_deadline'] == '':
                    continue
                known = p['settled_at'] if p['missed_deadline'] == 0 else p['settlement_deadline']
                if parse(known) <= parse(r['snapshot_at']):
                    prior.append(p['missed_deadline'])
            assert r[side + '_prior_late_rate'] == pytest.approx((sum(prior) + 0.5) / (len(prior) + 5))


def test_split_purges_unobservable_training_labels(sample):
    rows, _ = sample
    parts, excluded = chronological_split(rows)
    assert excluded['unlabelled'] > 0
    for left, right in [('train', 'validation'), ('validation', 'test')]:
        boundary = min(parse(r['snapshot_at']) for r in parts[right])
        for r in parts[left]:
            known = r['settled_at'] if r['missed_deadline'] == 0 else r['settlement_deadline']
            assert parse(known) < boundary
            assert parse(r['snapshot_at']) < boundary
    assert FEATURES == ['cash_coverage', 'share_coverage', 'hours_remaining']


def test_generator_reproducible():
    assert generate_dataset(30, 99) == generate_dataset(30, 99)
