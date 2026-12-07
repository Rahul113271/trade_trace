> Update: 6 December 2026 live acceptance PASSED. Separate operator, funding
> operator and auditor password sign-ins succeeded on the canonical Vercel site.
> Funding posted INR 998.90; operator settled Trade D for INR 1,000 / one ACME.
> Auditor reconciliation and session restoration after reload passed.
> This supersedes the earlier pending live-test checkpoints below.

# Resume-ready evidence

- Built a PostgreSQL securities-settlement simulator with FORCE RLS, scoped
  authorization and immutable double-entry journals; verified **100 simultaneous
  settlement requests** with **zero overspends** and **zero duplicate batches**
  after 80 successful-trade retries.
- Optimized an authorized **20,001-trade** query from **3725.981 ms to 74.659 ms**
  in local EXPLAIN ANALYZE measurements by evaluating permission scopes once per
  query; implemented transactionally maintained reconciliation summaries.
- Validated the React/FastAPI/Supabase simulator with **103 backend tests**, covering
  RLS, rollback, deadlocks, serialization retries, token validation and backup/restore.
- Evaluated an advisory model on **925 held-out synthetic trades**: ROC AUC **0.8837**, Brier loss **0.1337**.

Always say **local benchmark** and **synthetic test data**. Do not claim production
throughput, real-world accuracy, public hosting or remote CI success before verification.

Do not claim end-to-end public deployment on the resume until operator, funding
operator and auditor sign-ins plus a complete hosted settlement have been verified.
The 103 count is one complete backend suite, not a sum across repeated runs.
