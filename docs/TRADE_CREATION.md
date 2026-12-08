> Superseded intake terminology and lifecycle: see [executed-trade intake](INTAKE.md). Historical release evidence below is preserved.

# Register, score and settle

## Audit before implementation

Creation was administrator-seeded, with no POST endpoint or form. Existing read,
settle and fund grants could not safely establish permission to create a new
trade. Scoring was a one-shot worker with no durable user-visible job state.
Existing settlement locking, idempotency, journal constraints, RLS, JWT checks,
rate limits and the synthetic model are reused.

## Authorization and database design

An administrator provisions explicit (operator, buyer, seller) tuples in
creation_scopes. Both accounts must also be readable and be client accounts.
No rights are inferred from email addresses or a user's ability to see an ID.
Use scripts/grant_creation_scope.py with MIGRATION_DATABASE_URL and --operator,
--buyer, --seller UUID arguments. Normal application credentials cannot provision.

Creation uses tt_creator, a NOLOGIN/NOBYPASSRLS role with no ledger posting rights.
It creates an open trade, creator/timestamp metadata, scoped read/settle grants,
an actor-scoped request record and a pending scoring job in one transaction.
The creator gets settle/read. Existing readers of BOTH accounts get trade read;
funding and auditor roles never receive settle or creation rights automatically.
No cash, positions, entries or batches change during creation.

| Table | Operator | Funding / auditor | Internal access |
| --- | --- | --- | --- |
| creation_scopes | Own pairs through lookup function | Empty unless explicitly provisioned | Administrator writes |
| creation_requests | Own request replay through creation function | Creation denied without pair grant | Creator routine only |
| scoring_jobs | Scoped status and retry for settle-authorized open trades | Scoped status only | Model role processes jobs |

All three tables have enabled and forced RLS. Application roles have no direct
writes. Definer routines use fixed search_path and explicit EXECUTE grants.
Idempotency keys serialize through a transaction advisory lock: same actor/key
and identical payload returns the original trade; different payload conflicts.
Creation request tombstones are retained so old retries cannot create duplicates.

Only whole shares and integer paise are accepted. The security must exist in the
seller's position catalog. A positive share balance is not required at creation:
shortfalls are valid simulation cases. Deadlines must be within the next 48 hours,
matching the advisory workflow horizon. A balance check occurs during settlement.

## API and UI

GET /trade-options supplies authorized account pairs and security options.
POST /trades accepts label, buyer, seller, symbol, quantity, price_paise, deadline
(with timezone) and request_id. GET /trades/{id} opens a newly created trade.
POST /trades/{id}/score retries unavailable/failed scoring for an open trade.
All writes use existing identity checks and database rate limiting.

The registration form previews INR total, accepts a local deadline and converts it to UTC.
It retains the submitted payload/request ID per actor in tab storage for safe
retries after a timeout or reload. Changing inputs deliberately starts a new request.
After successful creation the detail panel opens and polls pending scoring status.

## Scoring and hosting tradeoffs

An optional daemon thread polls the durable queue every 15 seconds while the
Render web service is awake. Set SCORER_DATABASE_URL to the separate tt_scorer
credential, MODEL_PATH to the trusted artifact and MODEL_SHA256 to its pinned
hash. No paid cron or extra service is enabled. The API posting credential cannot
consume jobs; the scorer cannot create, fund or settle trades.

Each worker locks one pending job with FOR UPDATE SKIP LOCKED. Inference, score
save and status update commit together; a crash rolls back and leaves it pending.
The SQL feature snapshot is taken before inference while the trade is eligible.
A later commit remains a historical snapshot, never permission to settle.
Missing/tampered models or expired/settled trades become Unavailable; prediction
errors become Failed. The operator may retry failures while the trade is open.

Free-tier sleep pauses processing. The next startup resumes pending jobs, but
this is not an always-on scoring SLA. Without scorer configuration, the API shows
Unavailable while retaining queued work. Funding and settlement remain independent.
All scores retain timestamp, model version and the synthetic-data warning.

## Validation

Database tests cover role denial, pair escape, default deny, direct-write denial,
input checks, no ledger movement, replay, conflict, concurrent duplicate requests
and job rollback. API tests cover create/score/fund/settle/reconcile plus model
unavailability and recovery. See the release evidence for final suite counts and
live Trade E references.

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
