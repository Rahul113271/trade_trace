# TradeTrace Trade Settlement Dataset Card

**File:** `data/trade_settlement_dataset.csv`  
**Generator:** `scripts/generate_settlement_dataset.py` (deterministic seed `20261202`)  
**Rows:** 5,000 trade-level pre-deadline snapshots (2026-08-01 to 2026-12-02)

## Provenance & Licence

- **Provenance:** Synthetic anonymized securities-settlement dataset generated specifically for TradeTrace's settlement-risk modelling workflow. It does **not** contain real client, broker, or exchange records.
- **Currency units:** `INR` (Indian Rupee) for all monetary amounts (`total_cash_required`, `buyer_available_cash`, `pending_funding_amount`).
- **Timestamp timezone:** All timestamps are ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`).
- **Reuse licence:** MIT / internal synthetic demo data (free to use, modify, and redistribute within TradeTrace).

## Prediction Framing & Anti-Leakage Rules

Each row represents one trade at a recorded prediction snapshot (`snapshot_at`), strictly before `settlement_deadline`.

1. **Never feed outcome columns into model inputs:** `settled_at`, `outcome_observed_at`, `final_status`, and `missed_deadline` are outcome-only fields. `trade_id` is for tracking only.
2. **Do not label open trades as failed before their deadline:** Rows with `final_status = "still_open"` and `outcome_observed_at < settlement_deadline` (22 rows) are right-censored and have a blank `missed_deadline`.
3. **Explicit treatment of cancelled trades:** Rows with `final_status = "cancelled"` (95 rows) have a blank `missed_deadline` and should be filtered out (or explicitly mapped) before training a binary deadline-miss classifier.
4. **Causal historical rates:** `buyer_prior_late_rate` and `seller_prior_late_rate` are computed strictly chronologically using only outcomes observed at or before `snapshot_at` (with Bayesian smoothing `(+0.5) / (+5.0)`).

## Schema

### Core Columns
| Column | Type | Role | Description |
|---|---|---|---|
| `trade_id` | string | Tracking ID | Unique identifier (`TRD-0001` .. `TRD-5000`). Do not use as model input. |
| `snapshot_at` | timestamp (UTC) | Metadata / Split | Time input state was captured (`trade_created_at <= snapshot_at < settlement_deadline`). |
| `trade_created_at` | timestamp (UTC) | Input | Timestamp when the trade was created. |
| `settlement_deadline` | timestamp (UTC) | Input | Timestamp by which settlement must complete. |
| `security_id` | string | Input | Stable anonymized instrument ID (`SEC-001` .. `SEC-040`). |
| `quantity` | integer | Input | Number of shares/units the seller must deliver. |
| `total_cash_required` | decimal (INR) | Input | Total amount the buyer must pay, including fees. |
| `currency` | string | Input | Currency of cash obligation (`INR`). |
| `buyer_available_cash` | decimal (INR) | Input | Cash available for this trade at `snapshot_at` after reservations. |
| `seller_available_quantity` | integer | Input | Deliverable shares available at `snapshot_at` after reservations. |
| `settled_at` | timestamp (UTC) | **Outcome only** | Actual completion timestamp; blank if not settled. |
| `outcome_observed_at` | timestamp (UTC) | **Outcome only** | Timestamp through which the settlement outcome was checked. |
| `final_status` | string | **Outcome only** | `settled` (4,513), `still_open` (264), `rejected` (128), or `cancelled` (95). |

### Derived Columns (from Snapshot Inputs)
| Column | Formula / Meaning |
|---|---|
| `cash_coverage` | `buyer_available_cash / total_cash_required` |
| `share_coverage` | `seller_available_quantity / quantity` |
| `hours_remaining` | `(settlement_deadline - snapshot_at)` in hours |
| `trade_age_hours` | `(snapshot_at - trade_created_at)` in hours |
| `missed_deadline` | **Target:** `0` (3,799) if `final_status = "settled"` and `settled_at <= settlement_deadline`; `1` (1,084) if observation extends past `settlement_deadline` and not fully settled by then; blank (117) for right-censored `still_open` or `cancelled` trades. |

### Additional Realistic Features (Known at `snapshot_at`)
| Column | Description |
|---|---|
| `buyer_id`, `seller_id` | Anonymized counterparty IDs (`BUY-001`..`BUY-050`, `SEL-001`..`SEL-050`). |
| `prior_attempt_count` | Number of settlement attempts before `snapshot_at` (0–4). |
| `last_failure_reason` | Most recent failure reason known at `snapshot_at` (`none` when `prior_attempt_count = 0`). |
| `buyer_prior_late_rate`, `seller_prior_late_rate` | Smoothed historical late rates computed strictly from outcomes observed `<= snapshot_at`. |
| `pending_funding_amount`, `expected_funding_at` | Expected incoming buyer cash and ETA, if known at `snapshot_at`. |
| `pending_delivery_quantity`, `expected_delivery_at` | Expected incoming seller shares and ETA, if known at `snapshot_at`. |
| `matching_status` | Instruction match state (`matched`, `pending_affirmation`, `unmatched`, `alleged`). |
| `settlement_venue`, `settlement_cycle` | Venue (`NSE_NSDL`, `BSE_CDSL`, `OTC_DVP`, `CCIL_DVP`) and cycle (`T+0`, `T+1`, `T+2`). |
