"""Generate a realistic, leakage-free synthetic trade settlement dataset for TradeTrace.

Each row represents one trade at a recorded pre-deadline prediction snapshot (`snapshot_at`).
Historical counterparty late rates (`buyer_prior_late_rate`, `seller_prior_late_rate`)
are computed strictly chronologically using only outcomes observed before `snapshot_at`.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 20261202
NUM_TRADES = 5000
ROOT = Path(__file__).resolve().parents[1]
OUTPUT_CSV = ROOT / 'data' / 'trade_settlement_dataset.csv'

VENUES = ['NSE_NSDL', 'BSE_CDSL', 'OTC_DVP', 'CCIL_DVP']
VENUE_PROBS = [0.48, 0.27, 0.15, 0.10]

CYCLES = ['T+0', 'T+1', 'T+2']
CYCLE_PROBS = [0.08, 0.74, 0.18]

SECURITIES = [f'SEC-{i:03d}' for i in range(1, 41)]
BUYERS = [f'BUY-{i:03d}' for i in range(1, 51)]
SELLERS = [f'SEL-{i:03d}' for i in range(1, 51)]

FAILURE_REASONS = [
    'insufficient_cash',
    'insufficient_securities',
    'instruction_mismatch',
    'custodian_hold',
    'account_blocked',
]


def iso_utc(dt: datetime | None) -> str:
    if dt is None:
        return ''
    return dt.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')


def sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, x))))


@dataclass
class PriorOutcome:
    observed_at: datetime
    missed: int


def generate_dataset(num_trades: int = NUM_TRADES, seed: int = SEED) -> pd.DataFrame:
    rng = np.random.default_rng(seed)

    # Latent counterparty reliability (unknown to model; drives realistic behaviour)
    buyer_base_risk = {b: float(rng.beta(1.5, 11.0)) for b in BUYERS}
    seller_base_risk = {s: float(rng.beta(1.5, 12.0)) for s in SELLERS}

    # Reference prices per security in INR
    sec_prices = {sec: float(rng.uniform(120.0, 4800.0)) for sec in SECURITIES}

    # Generate trade creation timestamps across Aug 1, 2026 - Nov 30, 2026
    start_epoch = datetime(2026, 8, 1, 3, 30, tzinfo=UTC)
    observation_cutoff = datetime(2026, 12, 2, 4, 30, tzinfo=UTC)

    # Pre-generate sorted creation times so chronological history is natural
    offsets_hours = np.sort(rng.uniform(0, 122.5 * 24, size=num_trades))

    # Track observed outcomes per counterparty for strictly causal prior late rates
    buyer_history: dict[str, list[PriorOutcome]] = {b: [] for b in BUYERS}
    seller_history: dict[str, list[PriorOutcome]] = {s: [] for s in SELLERS}

    rows: list[dict[str, object]] = []

    for idx in range(num_trades):
        trade_id = f'TRD-{idx + 1:04d}'
        trade_created_at = start_epoch + timedelta(hours=float(offsets_hours[idx]))

        venue = str(rng.choice(VENUES, p=VENUE_PROBS))
        cycle = str(rng.choice(CYCLES, p=CYCLE_PROBS))
        if cycle == 'T+0':
            deadline_hours = float(rng.uniform(4.0, 10.0))
        elif cycle == 'T+1':
            deadline_hours = float(rng.uniform(20.0, 32.0))
        else:
            deadline_hours = float(rng.uniform(44.0, 56.0))

        settlement_deadline = trade_created_at + timedelta(hours=deadline_hours)

        # Snapshot taken strictly between creation and deadline
        # Keep most snapshots within 0.5 to 42 hours before deadline
        min_age = min(0.5, deadline_hours * 0.1)
        max_age = max(min_age + 0.25, deadline_hours - 0.5)
        age_hours = float(rng.uniform(min_age, max_age))
        snapshot_at = trade_created_at + timedelta(hours=age_hours)
        hours_remaining = (settlement_deadline - snapshot_at).total_seconds() / 3600.0

        security_id = str(rng.choice(SECURITIES))
        buyer_id = str(rng.choice(BUYERS))
        seller_id = str(rng.choice(SELLERS))

        quantity = int(rng.integers(10, 2500))
        unit_price = sec_prices[security_id] * float(rng.uniform(0.96, 1.04))
        fee_rate = 0.0005 if venue in ('NSE_NSDL', 'BSE_CDSL') else 0.0012
        total_cash_required = round(quantity * unit_price * (1.0 + fee_rate), 2)

        # Causal historical late rates: only outcomes with observed_at <= snapshot_at
        # AND settlement_deadline <= snapshot_at (or settled_at <= snapshot_at)
        b_hist = [h.missed for h in buyer_history[buyer_id] if h.observed_at <= snapshot_at]
        s_hist = [h.missed for h in seller_history[seller_id] if h.observed_at <= snapshot_at]
        # Smoothed Bayesian prior (alpha=1, beta=9 -> 0.10 prior when no history)
        buyer_prior_late_rate = round((sum(b_hist) + 0.5) / (len(b_hist) + 5.0), 4)
        seller_prior_late_rate = round((sum(s_hist) + 0.5) / (len(s_hist) + 5.0), 4)

        b_risk = buyer_base_risk[buyer_id]
        s_risk = seller_base_risk[seller_id]

        # Cash availability at snapshot
        cash_shortfall_prob = min(0.65, 0.08 + 1.4 * b_risk)
        if rng.random() < cash_shortfall_prob:
            cash_cov = float(rng.uniform(0.35, 0.98))
        else:
            cash_cov = float(rng.uniform(1.0, 1.85))
        buyer_available_cash = round(total_cash_required * cash_cov, 2)

        # Share availability at snapshot
        share_shortfall_prob = min(0.60, 0.06 + 1.3 * s_risk)
        if rng.random() < share_shortfall_prob:
            share_cov = float(rng.uniform(0.30, 0.98))
        else:
            share_cov = float(rng.uniform(1.0, 1.90))
        seller_available_quantity = int(round(quantity * share_cov))

        # Pending funding / delivery known at snapshot
        pending_funding_amount = 0.0
        expected_funding_at = None
        if buyer_available_cash < total_cash_required and rng.random() < 0.55:
            shortfall = total_cash_required - buyer_available_cash
            pending_funding_amount = round(shortfall * float(rng.uniform(0.6, 1.15)), 2)
            # Some expected before deadline, some tight/after
            eta_hours = float(rng.uniform(0.2, hours_remaining * 1.15))
            expected_funding_at = snapshot_at + timedelta(hours=eta_hours)

        pending_delivery_quantity = 0
        expected_delivery_at = None
        if seller_available_quantity < quantity and rng.random() < 0.50:
            short_qty = quantity - seller_available_quantity
            pending_delivery_quantity = max(1, int(round(short_qty * float(rng.uniform(0.6, 1.15)))))
            eta_hours = float(rng.uniform(0.2, hours_remaining * 1.15))
            expected_delivery_at = snapshot_at + timedelta(hours=eta_hours)

        # Matching status
        mismatch_prob = 0.07 + 0.35 * (b_risk + s_risk) / 2.0
        r_match = rng.random()
        if r_match > mismatch_prob:
            matching_status = 'matched'
        elif r_match > mismatch_prob * 0.45:
            matching_status = 'pending_affirmation'
        elif r_match > mismatch_prob * 0.15:
            matching_status = 'unmatched'
        else:
            matching_status = 'alleged'

        # Prior settlement attempts before snapshot
        attempt_lambda = (
            0.12
            + (0.6 if buyer_available_cash < total_cash_required else 0.0)
            + (0.5 if seller_available_quantity < quantity else 0.0)
            + (0.4 if matching_status != 'matched' else 0.0)
        )
        prior_attempt_count = int(min(4, rng.poisson(attempt_lambda)))
        if age_hours < 1.0:
            prior_attempt_count = 0

        if prior_attempt_count == 0:
            last_failure_reason = 'none'
        else:
            if buyer_available_cash < total_cash_required and seller_available_quantity >= quantity:
                last_failure_reason = str(rng.choice(['insufficient_cash', 'custodian_hold'], p=[0.8, 0.2]))
            elif seller_available_quantity < quantity and buyer_available_cash >= total_cash_required:
                last_failure_reason = str(rng.choice(['insufficient_securities', 'custodian_hold'], p=[0.8, 0.2]))
            elif matching_status != 'matched':
                last_failure_reason = 'instruction_mismatch'
            else:
                last_failure_reason = str(rng.choice(FAILURE_REASONS))

        # Derived coverages
        cash_coverage = round(buyer_available_cash / total_cash_required, 6)
        share_coverage = round(seller_available_quantity / quantity, 6)

        # Simulate actual outcome (strictly separated from input features)
        effective_cash = buyer_available_cash + (
            pending_funding_amount
            if (expected_funding_at is not None and expected_funding_at <= settlement_deadline)
            else 0.0
        )
        effective_shares = seller_available_quantity + (
            pending_delivery_quantity
            if (expected_delivery_at is not None and expected_delivery_at <= settlement_deadline)
            else 0.0
        )

        eff_cash_cov = min(1.5, effective_cash / total_cash_required)
        eff_share_cov = min(1.5, effective_shares / quantity)

        logit_miss = (
            -2.15
            + 4.4 * max(0.0, 1.0 - eff_cash_cov)
            + 4.2 * max(0.0, 1.0 - eff_share_cov)
            + (1.35 if matching_status != 'matched' else 0.0)
            + 0.38 * prior_attempt_count
            + 2.2 * (b_risk + s_risk)
            - 0.045 * min(hours_remaining, 36.0)
        )
        miss_prob = sigmoid(logit_miss)
        will_miss = bool(rng.random() < miss_prob)

        # Determine observation window & special statuses (cancelled, right-censored still_open)
        # Right-censored open trades near observation_cutoff (deadline > observation_cutoff)
        if settlement_deadline > observation_cutoff:
            # Cannot observe past observation_cutoff
            outcome_observed_at = observation_cutoff
            if not will_miss and rng.random() < 0.45 and snapshot_at + timedelta(hours=0.5) < observation_cutoff:
                # Settled early before observation_cutoff
                max_span = (observation_cutoff - snapshot_at).total_seconds() / 3600.0
                settled_at = snapshot_at + timedelta(hours=float(rng.uniform(0.2, max_span)))
                final_status = 'settled'
                missed_deadline: int | str = 0
                history_obs_at = settled_at
            else:
                settled_at = None
                final_status = 'still_open'
                missed_deadline = ''  # Do NOT label open trade as failed before deadline passes
                history_obs_at = None
        else:
            # Observation extends past settlement_deadline
            obs_lag = float(rng.uniform(2.0, 24.0))
            outcome_observed_at = min(observation_cutoff, settlement_deadline + timedelta(hours=obs_lag))
            if outcome_observed_at < settlement_deadline:
                outcome_observed_at = settlement_deadline + timedelta(minutes=30)

            # Small fraction (~2%) cancelled
            if rng.random() < 0.02:
                settled_at = None
                final_status = 'cancelled'
                missed_deadline = ''  # Explicit treatment needed before training
                history_obs_at = None
            elif not will_miss:
                # Settled on time (between snapshot_at and settlement_deadline)
                span_hours = (settlement_deadline - snapshot_at).total_seconds() / 3600.0
                settled_at = snapshot_at + timedelta(hours=float(rng.uniform(0.05 * span_hours, 0.96 * span_hours)))
                final_status = 'settled'
                missed_deadline = 0
                history_obs_at = settled_at
            else:
                # Missed deadline: ~65% settle late, ~22% still_open past deadline, ~13% rejected
                r_fail = rng.random()
                if r_fail < 0.65:
                    late_hours = float(rng.uniform(0.5, 48.0))
                    settled_at = settlement_deadline + timedelta(hours=late_hours)
                    if settled_at > outcome_observed_at:
                        outcome_observed_at = min(observation_cutoff, settled_at + timedelta(hours=2.0))
                    if settled_at > outcome_observed_at:
                        # Still open at observation_cutoff even though deadline passed
                        settled_at = None
                        final_status = 'still_open'
                        missed_deadline = 1
                        history_obs_at = settlement_deadline
                    else:
                        final_status = 'settled'
                        missed_deadline = 1
                        history_obs_at = settled_at
                elif r_fail < 0.87:
                    settled_at = None
                    final_status = 'still_open'
                    missed_deadline = 1
                    history_obs_at = settlement_deadline
                else:
                    settled_at = None
                    final_status = 'rejected'
                    missed_deadline = 1
                    history_obs_at = settlement_deadline

        if history_obs_at is not None and isinstance(missed_deadline, int):
            buyer_history[buyer_id].append(PriorOutcome(observed_at=history_obs_at, missed=missed_deadline))
            seller_history[seller_id].append(PriorOutcome(observed_at=history_obs_at, missed=missed_deadline))

        rows.append(
            {
                # Identifiers & timestamps
                'trade_id': trade_id,
                'snapshot_at': iso_utc(snapshot_at),
                'trade_created_at': iso_utc(trade_created_at),
                'settlement_deadline': iso_utc(settlement_deadline),
                # Core trade & liquidity inputs (known at snapshot_at)
                'security_id': security_id,
                'quantity': quantity,
                'total_cash_required': f'{total_cash_required:.2f}',
                'currency': 'INR',
                'buyer_available_cash': f'{buyer_available_cash:.2f}',
                'seller_available_quantity': seller_available_quantity,
                # Additional realistic features (known at snapshot_at)
                'buyer_id': buyer_id,
                'seller_id': seller_id,
                'prior_attempt_count': prior_attempt_count,
                'last_failure_reason': last_failure_reason,
                'buyer_prior_late_rate': f'{buyer_prior_late_rate:.4f}',
                'seller_prior_late_rate': f'{seller_prior_late_rate:.4f}',
                'pending_funding_amount': f'{pending_funding_amount:.2f}',
                'expected_funding_at': iso_utc(expected_funding_at),
                'pending_delivery_quantity': pending_delivery_quantity,
                'expected_delivery_at': iso_utc(expected_delivery_at),
                'matching_status': matching_status,
                'settlement_venue': venue,
                'settlement_cycle': cycle,
                # Derived model features (calculated from snapshot inputs)
                'cash_coverage': f'{cash_coverage:.6f}',
                'share_coverage': f'{share_coverage:.6f}',
                'hours_remaining': f'{hours_remaining:.4f}',
                'trade_age_hours': f'{age_hours:.4f}',
                # Outcome-only columns (NEVER feed into prediction inputs)
                'settled_at': iso_utc(settled_at),
                'outcome_observed_at': iso_utc(outcome_observed_at),
                'final_status': final_status,
                'missed_deadline': missed_deadline,
            }
        )

    return pd.DataFrame(rows)


def validate_dataset(df: pd.DataFrame) -> None:
    snap = pd.to_datetime(df['snapshot_at'], utc=True)
    created = pd.to_datetime(df['trade_created_at'], utc=True)
    deadline = pd.to_datetime(df['settlement_deadline'], utc=True)
    obs = pd.to_datetime(df['outcome_observed_at'], utc=True)
    settled = pd.to_datetime(df['settled_at'], utc=True, errors='coerce')

    assert (created <= snap).all(), 'Found snapshot_at before trade_created_at'
    assert (snap < deadline).all(), 'Found snapshot_at not strictly before settlement_deadline'
    assert df['trade_id'].is_unique, 'Duplicate trade_id found'
    assert ((df['prior_attempt_count'] == 0) == (df['last_failure_reason'] == 'none')).all(), (
        "last_failure_reason must be 'none' iff prior_attempt_count == 0"
    )

    # Ensure open trades with observation before deadline are NOT labelled as failed
    censored = (df['final_status'] == 'still_open') & (obs < deadline)
    assert (df.loc[censored, 'missed_deadline'] == '').all(), 'Censored open trades must have blank missed_deadline'

    # Ensure settled on-time == 0, settled late == 1
    on_time = (df['final_status'] == 'settled') & (settled <= deadline)
    late = (df['final_status'] == 'settled') & (settled > deadline)
    assert (df.loc[on_time, 'missed_deadline'] == 0).all(), 'On-time settled must have missed_deadline == 0'
    assert (df.loc[late, 'missed_deadline'] == 1).all(), 'Late settled must have missed_deadline == 1'


def main() -> None:
    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    df = generate_dataset()
    validate_dataset(df)
    df.to_csv(OUTPUT_CSV, index=False, quoting=csv.QUOTE_MINIMAL)

    print(f'Wrote {len(df)} rows to {OUTPUT_CSV}')
    print('\nfinal_status distribution:')
    print(df['final_status'].value_counts(dropna=False).to_string())
    print('\nmissed_deadline distribution (blank = censored/cancelled):')
    print(df['missed_deadline'].replace('', '<blank>').value_counts().to_string())


if __name__ == '__main__':
    main()
