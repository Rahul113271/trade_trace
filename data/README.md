# Synthetic settlement dataset

The original `trade_settlement_dataset.csv` is preserved byte-for-byte. Its SHA-256 is
`a50e3add3f263257e400b14ef5dae339c4ba40572d2ec76fd50c12c331f5eac7`.
The original Antigravity generator is preserved as `scripts/generate_settlement_dataset_original.py`.

Run `python scripts/generate_settlement_dataset.py` from the project root to create
`data/trade_settlement_dataset_v2.csv`, its provenance JSON, and the separate
`trade_settlement_v2_outcome_audit.csv`. Use the project's Python environment with
the backend requirements installed. The v2 generator requires NumPy, not pandas.
Running it regenerates v2 deterministically and never overwrites the original CSV.

The simulator samples expected funding and delivery at prediction time, then
separately samples delayed/missing arrivals and unplanned rescue transfers.
Settlement requires sufficient cash, shares, matching instructions, and operational
readiness. Actual readiness events are written only to the audit CSV, never used
as training features. All snapshots precede the deadline and observation cutoff.
Historical late rates use a complete event stream swept in snapshot order.

An on-time settlement is observable at completion; a deadline miss is observable
at the deadline. Cancelled, rejected, and unresolved pre-deadline trades have no
training label. This target describes deadline misses among non-cancelled,
non-rejected trades; it is not a prediction of every possible terminal failure.

Run `python scripts/train_settlement_dataset.py` to compare a constant baseline,
scaled logistic regression, and histogram gradient boosting. Snapshot dates define
60/20/20 chronological partitions before exclusions. Training/validation rows with
outcomes not known before the next partition are purged. Selection uses validation
Brier loss; the later test set is used only for reporting. The three inputs are
recomputed cash coverage, share coverage, and hours remaining. Scalers are fit on
training data only. No IDs, outcomes, or hidden audit events enter the model.

Results: `models/settlement-v2-evaluation.json`.
Candidate: `models/settlement-v2-candidate.joblib` (trusted local artifact only).
These files do not replace the active model or modify deployment secrets.
Run `python scripts/prepare_settlement_model.py` to verify the candidate and dataset
hashes and prepare `models/settlement-hgb-v2.joblib`. The worker supports this tree
model using one-feature reference comparisons (100% cash, 100% shares, 24 hours),
not additive or causal explanations. It supports horizons through 56 hours and
flags inputs outside observed training ranges. Settlement remains independent.

Local integration verified December 2, 2026: the ignored root environment pins
the prepared model's SHA-256, and the separate scorer saved a new prediction for
Trade C — AI demo in Supabase. Trade B's settled history is unchanged. The scoped
application view can read the new prediction. Frontend production build passed;
43 backend tests passed, including isolated PostgreSQL scoring and posting tests.
The original evaluation report describes the candidate at training time; this
paragraph records its subsequent integration. No real-data validation is claimed.

Limitations: fully synthetic data, assumed transfer/reliability distributions,
independent resources for each trade, and illustrative calendar-hour settlement
cycles. Venue names are labels, not faithful venue simulations. No business-day
calendars, shared-account contention, or real counterparties are modelled.
Counterparties may recur across chronological splits; this does not test unseen
counterparties. Performance is not evidence of real-world predictive accuracy.

Focused checks:
`PYTHONPATH=backend python -m pytest backend/tests/test_dataset_pipeline.py backend/tests/test_scoring.py -m "not integration" -q`
On PowerShell, set `$env:PYTHONPATH='backend'` before the Python command.
