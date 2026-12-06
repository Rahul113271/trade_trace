# Resume-ready evidence

- Built a PostgreSQL securities-settlement simulator with FORCE RLS, scoped
  authorization and immutable double-entry journals; verified **100 simultaneous
  settlement requests** with **zero overspends** and **zero duplicate batches**
  after 80 successful-trade retries.
- Optimized an authorized **20,001-trade** query from **3725.981 ms to 74.659 ms**
  in local EXPLAIN ANALYZE measurements by evaluating permission scopes once per
  query; implemented transactionally maintained reconciliation summaries.
- Extended a React/FastAPI/Supabase system from **55 passing backend tests to 87**
  in the full regression run, covering RLS, rollback, deadlocks, SERIALIZABLE retries,
  token validation and actual PostgreSQL backup/restore; added frontend refresh tests.
- Trained a six-feature advisory HGB model with chronological sigmoid calibration,
  achieving **0.8837 ROC AUC / 0.1337 Brier loss on 925 held-out synthetic trades**;
  documented permutation importance, calibration and detected history-feature drift.

Always say **local benchmark** and **synthetic test data**. Do not claim production
throughput, real-world accuracy, public hosting or remote CI success before verification.
