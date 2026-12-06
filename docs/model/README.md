# Advisory model v3

This is a synthetic demonstration, not a validated forecast of real securities
settlement. Functional test success does not establish predictive validity.

Inputs: cash coverage, share coverage, hours remaining, average smoothed buyer/
seller historical late rate, log(1 + INR trade value), and UTC snapshot hour.
History includes only outcomes known by the snapshot: on-time completion is known
at settlement, a miss at its deadline. Unknown future outcomes are excluded.
Training uses the same formulas as the SQL snapshot; no IDs or outcomes enter X.

Chronological splits: 2,868 training rows, 954 calibration rows, 925 test rows.
The HGB specification is fixed before training. A sigmoid calibrator fits only
the later validation partition; test data is used for reporting and permutation
importance, not selecting/refitting the model. Test ROC AUC **0.883686**, Brier
loss **0.133716**. See [complete metrics](evaluation.json).

![Calibration and permutation importance](diagnostics.png)

Permutation importance uses ten repeats and reports increased Brier loss after
shuffling. History contributes predictive information in this simulation. Trade
size has approximately zero/negative importance and hour contributes little;
adding features is not evidence that they improve prediction. Correlated features
can mask importance; these are model diagnostics, not causal effects.

Drift monitoring compares current feature histograms with training quantile bins
using PSI. A 0.2 threshold is a heuristic, with at least 100 observations required.
The chronological test data triggers a **history-feature drift alert (PSI 1.493)**:
history estimates change as counterparties accumulate observations. Do not hide
this alert or interpret it as a measured accuracy drop. Investigate on real labelled
data before making any production claim. Small demo batches report insufficient
sample rather than claiming no drift.

Run `python scripts/train_advisory_v3.py` to reproduce plots and the candidate.
The reviewed 234 KB artifact is versioned with its manifest hash; the worker checks
the deployment-pinned SHA-256 before loading. Never load user-uploaded joblib files.
Existing v1/v2 saved scores retain their original versions and are not overwritten.

Scheduled scoring uses the Render cron deployment configuration (15-minute cadence).
A PostgreSQL advisory transaction lock prevents overlapping workers; a per-version
15-minute freshness filter avoids duplicate scheduled scores. Each invocation reads
at most 1,000 eligible trades, earliest deadline first. This bounded demo worker is
not a distributed work queue. Settlement never waits for or loads the model.

References: [calibration](https://scikit-learn.org/stable/modules/calibration.html),
[permutation importance](https://scikit-learn.org/stable/modules/permutation_importance.html).
