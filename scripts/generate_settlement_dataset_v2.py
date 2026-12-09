"""Synthetic independent-trade event simulation, not real market evidence."""

import csv
import hashlib
import heapq
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'data/trade_settlement_dataset_v2.csv'
SEED = 20261202
CUTOFF = datetime(2026, 12, 2, 4, 30, tzinfo=UTC)


def stamp(t):
    return t.isoformat().replace('+00:00', 'Z') if t else ''


def parse(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00')) if s else None


def later(t, hours):
    return t + timedelta(seconds=max(1, round(float(hours) * 3600)))


def generate_dataset(n=5000, seed=SEED):
    rng = np.random.default_rng(seed)
    start = datetime(2026, 8, 1, 3, 30, tzinfo=UTC)
    buyers, sellers = rng.beta(1.5, 11, 50), rng.beta(1.5, 12, 50)
    rows, audit = [], []
    for i in range(n):
        created = later(start, rng.uniform(0, (CUTOFF - start).total_seconds() / 3600 - 2))
        cycle = str(rng.choice(['T+0', 'T+1', 'T+2'], p=[0.08, 0.74, 0.18]))
        deadline = later(created, rng.uniform(*{'T+0': (4, 10), 'T+1': (20, 32), 'T+2': (44, 56)}[cycle]))
        latest = min(deadline - timedelta(minutes=30), CUTOFF - timedelta(seconds=1))
        snap = later(created, rng.uniform(0.5, (latest - created).total_seconds() / 3600))
        remaining = (deadline - snap).total_seconds() / 3600
        bi, si = int(rng.integers(50)), int(rng.integers(50))
        br, sr = buyers[bi], sellers[si]
        qty = int(rng.integers(10, 2500))
        required = round(qty * rng.uniform(120, 4800) * 1.0005, 2)
        cash = round(
            required * (rng.uniform(0.35, 0.98) if rng.random() < 0.08 + 1.4 * br else rng.uniform(1, 1.85)), 2
        )
        shares = round(qty * (rng.uniform(0.3, 0.98) if rng.random() < 0.06 + 1.3 * sr else rng.uniform(1, 1.9)))
        funding = round(max(0, required - cash) * rng.uniform(0.6, 1.15), 2) if rng.random() < 0.55 else 0
        delivery = max(1, round((qty - shares) * rng.uniform(0.6, 1.15))) if shares < qty and rng.random() < 0.5 else 0
        feta = later(snap, rng.uniform(0.2, remaining * 1.15)) if funding else None
        deta = later(snap, rng.uniform(0.2, remaining * 1.15)) if delivery else None
        matched = rng.random() > 0.07 + 0.175 * (br + sr)
        matching = 'matched' if matched else str(rng.choice(['pending_affirmation', 'unmatched', 'alleged']))
        attempts = int(min(4, rng.poisson(0.12 + 0.6 * (cash < required) + 0.5 * (shares < qty) + 0.4 * (not matched))))
        if (snap - created).total_seconds() < 3600:
            attempts = 0
        reason = (
            'none'
            if not attempts
            else 'insufficient_cash'
            if cash < required
            else 'insufficient_securities'
            if shares < qty
            else 'instruction_mismatch'
            if not matched
            else 'custodian_hold'
        )

        def ready(current, need, pending, eta, risk):
            if current >= need:
                return snap, current
            events = []
            # Expected transfers can arrive late or fail entirely. Unplanned
            # rescue transfers are separate events, hidden from model inputs.
            if pending and rng.random() > 0.08 + risk:
                events.append((later(eta, rng.exponential(2 + 12 * risk)), pending))
            if rng.random() < 0.80 - risk:
                events.append((later(snap, rng.exponential(10 + 36 * risk)), need - current))
            balance = current
            for time, amount in sorted(events):
                balance += amount
                if balance + 1e-8 >= need:
                    return time, balance
            return None, balance

        cr, cb = ready(cash, required, funding, feta, br)
        srtime, sb = ready(shares, qty, delivery, deta, sr)
        mr = snap if matched else later(snap, rng.exponential(8 + 20 * (br + sr)))
        opr = later(snap, rng.exponential(1 + 12 * (br + sr)))
        special = rng.random()
        cancelled, rejected = special < 0.02, 0.02 <= special < 0.045
        completion = (
            later(max(cr, srtime, mr, opr), rng.uniform(0.05, 0.8))
            if cr and srtime and not cancelled and not rejected
            else None
        )
        settled = completion if completion and completion <= CUTOFF else None
        status = 'cancelled' if cancelled else 'rejected' if rejected else 'settled' if settled else 'still_open'
        label = (
            '' if cancelled or rejected else 0 if settled and settled <= deadline else 1 if deadline <= CUTOFF else ''
        )
        row = dict(
            trade_id=f'TRD-{i + 1:04d}',
            snapshot_at=stamp(snap),
            trade_created_at=stamp(created),
            settlement_deadline=stamp(deadline),
            security_id=f'SEC-{rng.integers(1, 41):03d}',
            quantity=qty,
            total_cash_required=required,
            currency='INR',
            buyer_available_cash=cash,
            seller_available_quantity=shares,
            buyer_id=f'BUY-{bi + 1:03d}',
            seller_id=f'SEL-{si + 1:03d}',
            prior_attempt_count=attempts,
            last_failure_reason=reason,
            buyer_prior_late_rate=0.0,
            seller_prior_late_rate=0.0,
            pending_funding_amount=funding,
            expected_funding_at=stamp(feta),
            pending_delivery_quantity=delivery,
            expected_delivery_at=stamp(deta),
            matching_status=matching,
            settlement_venue=str(rng.choice(['NSE_NSDL', 'BSE_CDSL', 'OTC_DVP', 'CCIL_DVP'])),
            settlement_cycle=cycle,
            cash_coverage=cash / required,
            share_coverage=shares / qty,
            hours_remaining=remaining,
            trade_age_hours=(snap - created).total_seconds() / 3600,
            settled_at=stamp(settled),
            outcome_observed_at=stamp(CUTOFF),
            final_status=status,
            missed_deadline=label,
        )
        rows.append(row)
        audit.append(
            dict(
                trade_id=row['trade_id'],
                cash_ready_at=stamp(cr),
                shares_ready_at=stamp(srtime),
                cash_at_ready=cb,
                shares_at_ready=sb,
                instructions_ready_at=stamp(mr),
                operational_ready_at=stamp(opr),
            )
        )
    # Complete event stream, swept by snapshot time, not trade creation order.
    events = []
    for row in rows:
        if row['missed_deadline'] != '':
            known = row['settlement_deadline'] if row['missed_deadline'] else row['settled_at']
            heapq.heappush(
                events, (parse(known), row['trade_id'], row['buyer_id'], row['seller_id'], row['missed_deadline'])
            )
    history = {}
    rows.sort(key=lambda r: (r['snapshot_at'], r['trade_id']))
    for row in rows:
        while events and events[0][0] <= parse(row['snapshot_at']):
            _, _, buyer, seller, miss = heapq.heappop(events)
            for party in (buyer, seller):
                count, late = history.get(party, (0, 0))
                history[party] = count + 1, late + miss
        for side in ('buyer', 'seller'):
            count, late = history.get(row[side + '_id'], (0, 0))
            row[side + '_prior_late_rate'] = (late + 0.5) / (count + 5)
    return rows, audit


def validate_dataset(rows, audit):
    by_id = {a['trade_id']: a for a in audit}
    assert len({r['trade_id'] for r in rows}) == len(rows)
    for r in rows:
        snap, created, deadline, obs, settled = [
            parse(r[k])
            for k in ('snapshot_at', 'trade_created_at', 'settlement_deadline', 'outcome_observed_at', 'settled_at')
        ]
        assert created <= snap < deadline and snap <= obs
        assert (r['prior_attempt_count'] == 0) == (r['last_failure_reason'] == 'none')
        assert abs(r['hours_remaining'] - (deadline - snap).total_seconds() / 3600) < 1e-9
        if r['final_status'] in ('cancelled', 'rejected'):
            assert r['missed_deadline'] == '' and settled is None
        elif settled:
            assert snap < settled <= obs and r['missed_deadline'] == int(settled > deadline)
            a = by_id[r['trade_id']]
            assert a['cash_at_ready'] + 1e-8 >= r['total_cash_required'] and a['shares_at_ready'] >= r['quantity']
            for k in ('cash_ready_at', 'shares_ready_at', 'instructions_ready_at', 'operational_ready_at'):
                assert parse(a[k]) and parse(a[k]) <= settled
        else:
            assert r['missed_deadline'] == (1 if deadline <= obs else '')


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    rows, audit = generate_dataset()
    validate_dataset(rows, audit)
    write_csv(OUTPUT, rows)
    write_csv(OUTPUT.with_name('trade_settlement_v2_outcome_audit.csv'), audit)
    manifest = dict(
        version='settlement-simulator-v2',
        seed=SEED,
        rows=len(rows),
        sha256=hashlib.sha256(OUTPUT.read_bytes()).hexdigest(),
        source='Fully synthetic. No real trades or exchange data.',
        excluded_targets='Cancelled, rejected, and unresolved pre-deadline trades.',
        limitations=[
            'Independent resources per trade; no shared-account contention.',
            'Calendar-hour cycles are illustrative, not exchange business calendars.',
            'Arrival and reliability distributions are assumptions.',
        ],
    )
    OUTPUT.with_suffix('.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
