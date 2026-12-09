## 8 December 2026: executed-trade intake candidate

- Local browser: registered Local intake acceptance (9504414d-485e-4da8-a84a-ada3e014df50), observed CAPTURED, automatic synthetic v3 score (6.4%), explicit VALIDATED, then SETTLED. Batch a6a5354d-24a4-488f-8bd6-81914f17bd57 had two cash and two securities entries and matched reconciliation.
- Local feed: 3 accepted, 1 duplicate, 2 rejected; replay accepted zero new trades.
- Full backend regression: **132 passed, zero skipped**, 735.74 seconds. Afterward, a hosted migration permission difference was fixed and both upgrade tests passed using a non-superuser migration administrator; this targeted run is not added to the full-suite count.
- Four new provisioning tests passed in 48.73 seconds. They cover append-only inventory provisioning/replay, two-operator inventory, an operator without existing trades, and denial of an out-of-scope audit reference.
- Frontend: 5 tests, TypeScript and production build passed. Python correctness lint passed. Existing animation dependency and bundle-size warnings remain.
- Both intake migrations applied to hosted Supabase. Verified 21 FORCE RLS tables, 13 active securities and one checker scope. Inventory provisioning added 26 entries in one balanced opening batch (57 entries / 11 batches total). The original 31 entries retain digest 4a883f7d62966e3191843c4556830c26.
- Release commit 859db6f pushed. Vercel deployment dpl_7c7BqykYFvDKrSSwLh2GnVhZ6LyY is READY. Render still reports old commit 6071046 despite auto-deploy enabled; dashboard requires user sign-in. GitHub Actions run 48070578171 was in progress at this checkpoint.
- Hosted four-eyes acceptance remains pending until the backend release. The browser evidence above uses the isolated local demo database.

## 7 December 2026: trade creation release

- Full backend suite: **103 passed, zero skipped**, 303.91 seconds on local PostgreSQL 17. This is one complete run, not a sum of runs.
- Frontend: 3 tests, TypeScript and production build passed. Python correctness lint and whitespace checks passed.
- GitHub Actions [run 47779651164](https://github.com/Rahul113271/trade_trace/actions/runs/47779651164) succeeded for application commit `6071046`.
- Render deploy `dep-dcb6pde8bjmc73cdh03g` is live and Vercel `dpl_EQagkyXqNNUkXLAhaJDV3HTsXNTk` is READY for that commit.
- Applied the additive creation migration: existing 27 journal entries and 9 batches were preserved. All 15 private tables have enabled and forced RLS. The app, creator and scorer roles are neither superusers nor BYPASSRLS roles.
- Signed in through the public browser as operator, funding operator and auditor. Operator created **Trade E - complete workflow**, UUID `892636fa-d7b6-461e-8743-d0e545a49f11`, for one ACME share at INR 1,000.
- Created at 13:53:12 IST; automatically scored at 13:53:15 IST on 7 December, before its deadline. The stored synthetic v3 probability is 0.054704584 (5.5% displayed).
- Settlement committed at 13:53:39 IST, batch `33c3c954-c660-4ee6-91f1-562a00d50b4b`. Independent hosted SQL confirmed exactly one settlement batch, two INR entries netting zero and two ACME entries netting zero. Browser reconciliation balances matched.
- Trade E already had sufficient resources, so no additional live funding was needed. The automated API integration test separately covers creation, scoring, shortfall, funding, retry and reconciliation.
- Funding role has no creation control; auditor can read E's score, history and reconciliation and has no create/fund/settle controls. Backend tests verify denial independently of hidden buttons.
- Paid scoring cron remains disabled. The separate-credential scoring thread runs while the free Render web service is awake; sleep pauses queued work until startup. Scores remain advisory and based on synthetic data.

> Update: 6 December 2026 live acceptance PASSED. Separate operator, funding
> operator and auditor password sign-ins succeeded on the canonical Vercel site.
> Funding posted INR 998.90; operator settled Trade D for INR 1,000 / one ACME.
> Auditor reconciliation and session restoration after reload passed.
> This supersedes the earlier pending live-test checkpoints below.

# Validation — 6 December 2026 release

- Full backend regression: **87 passed, zero skipped**, 266.99 seconds on the local
  PostgreSQL 17 test database. Baseline before the hardening work: 55 passed.
- Frontend: all 3 tests, TypeScript type check and Vite production build passed.
- Python correctness lint (E9/F63/F7/F82) and git whitespace checks passed.
- Rehearsed all five forward migrations against a separate copy of the hosted
  business data: 19 journal entries and six batches preserved; repeat migration
  was a no-op. The snapshot is local and excluded from the repository.
- Applied the five migrations atomically to hosted Supabase. Verified five checksum
  records, 19 entries, six batches, zero unbalanced asset/batch groups, zero tables
  missing enabled/forced RLS, and zero operator reconciliation mismatches.
- The pg_cron retention job exists but is **inactive**. Paid scoring cron is not
  included in the default Render deployment and remains disabled by request.
- GitHub CI passed at `ca84299`, including backend/frontend checks and both Docker builds.
- Render and Vercel production deployments are live at the URLs in docs/DEPLOYMENT.md.
  Public health/readiness/docs returned 200; missing/invalid tokens returned 401;
  trusted/untrusted CORS preflights returned 200/400 respectively. A real browser
  rendered the sign-in form. Public password sign-ins and a full settlement cycle
  remain manual validation items.
- The Supabase advisor reported leaked-password protection disabled; it remains
  an account configuration item, not a database migration.

Local test warnings: Starlette's httpx TestClient deprecation, and a deliberately
short HMAC key used by the algorithm-confusion rejection test. No test failed.

## Earlier validation history (superseded counts)

# Validation â€” updated 5 December 2026

## Role dashboard and connection recovery update

Subsequent session failure investigation found repeated ImmatureSignatureError
rejections. Windows Time reported an unsynchronized local CMOS clock. Added a
fixed 30-second JWT leeway for small timing differences, following PyJWT's clock
skew mechanism. Signature, issuer, audience and required claims remain validated;
the allowance also applies to expiry. Fifteen authentication tests passed,
including small future iat/nbf acceptance, rejection at 120 seconds in the future,
and rejection of expiry beyond the allowance. API restarted with the change.
The clock-skew magnitude of the original rejected tokens was not captured, so
fresh live sign-in is still needed to confirm resolution on this workstation.

50 backend tests passed in the latest full run, including the new dashboard
capability/scope checks, connection-establishment retry, and safe read-failure
messages. No integration tests were skipped. TypeScript and the frontend
production build passed. Live read-only checks of the consolidated dashboard
function against hosted PostgreSQL returned the intended capabilities and data
for operator, funding operator, and auditor. These checks used the configured
actor UUIDs and do not constitute live password-sign-in browser tests.

The local API was restarted; health returned OK and unauthenticated /dashboard
access returned 401. The frontend now distinguishes role-specific landing views,
displays the signed-in identity, hides unauthorized funding forms, and separates
loading failures from empty datasets. Full fresh browser retesting remains needed.

The prior logs contained connection failures without SQLSTATE. Read-only role
checks succeeded, so an incorrect role grant was not reproduced. Consolidating
three connections into one and retrying only connection establishment addresses
transient connection failures without weakening authorization or replaying writes.

## Earlier validation (2 December 2026)

## Backend and database

The latest full backend run passed 43 tests, with no skipped cases, against
isolated PostgreSQL 17.7. It covered authentication, scope, role separation,
concurrent retries, overspending prevention, rollback, rate limits, log handling,
scoring isolation, dataset generation, and tree-model scoring.
Two new recovery tests then passed separately: 45 passing checks across these runs.

## Backup recovery

A real pg_dump/pg_restore rehearsal restored a fresh local database containing
3 batches and 11 journal entries (opening, funding, and settlement).
Cash, shares, and journal totals reconciled. Original failed-request replay and
settled-trade replay survived restore. Direct ledger insertion remained denied.
A second restore into the populated target was correctly refused. The temporary
restore database was removed after verification. Hosted Supabase disaster recovery
and provider backups were not exercised by this local rehearsal.

PostgreSQL 17.11 client tools were obtained from EDB's Windows binary archive;
the published SHA-256 was verified before extraction. Tools are kept in the chat
workspace's work/pg-clients directory. They were not installed system-wide.

## Frontend and local runtime

TypeScript and the Vite production build passed after adding model explanations
and refreshing the selected trade timeline on Refresh. Browser visual inspection
was previously blocked by declined origin permission; it has not been bypassed.
The user reported successful role tests. A full fresh browser acceptance run,
including expired-session recovery, remains unverified by the agent.

## Dependencies

Current npm production dependency audit: zero known vulnerabilities.
Current pip-audit of the installed Python environment: no known vulnerabilities.
These scans do not establish that the application is free of security defects.

## Supabase and model

Supabase Auth, private schema, dedicated roles, and verified PostgreSQL TLS are
configured. Trade B was verified settled. The separate scorer wrote an open Trade C
prediction using synthetic-settlement-hgb-v2 before its deadline; the operator's
scoped view successfully read it. The model is pinned by SHA-256 in ignored local
configuration. Settlement does not load or depend on the model.

The corrected 5,000-row synthetic dataset was split chronologically, with unlabelled
rows excluded and unavailable outcomes purged at partition boundaries. Training:
2,868; validation: 954; test: 925. Validation selected histogram gradient boosting.
Test ROC AUC: 0.8813; Brier loss: 0.1362. These are synthetic-only metrics.
External real-data work is deferred at the user's request.

## Remaining environment-specific work

- User/browser check of current model display, Refresh, and session recovery.
- Live Supabase signing-key rotation drill; test fixtures use controlled test keys.
- Public hosting/domain, HTTPS, edge limits, monitoring, load tests, and operational
  backup retention/recovery configuration if this demo is deployed publicly.
- Docker Compose run on a machine with Docker Desktop (not installed here).
- GitHub remote/CI execution (workflow prepared locally; no remote run claimed).

Scoring remains an explicitly invoked independent worker, not a scheduled service.
Funding batches appear in reconciliation; the trade timeline lists attempts/scores.
The development demo is not a production-certified financial system.
