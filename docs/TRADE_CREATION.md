# Create, score and settle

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

The form previews INR total, accepts a local deadline and converts it to UTC.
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
