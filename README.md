# TradeTrace

A securities-settlement simulator focused on PostgreSQL correctness: scoped access,
atomic cash/share posting, durable idempotency, immutable double-entry journals,
concurrency control and reconciliation. React + TypeScript provides role-specific
workspaces; Supabase Auth identifies users; FastAPI verifies requests; PostgreSQL
commits movements. A separate scikit-learn worker supplies advisory synthetic risk
scores. No real money, exchange or brokerage integration.

## Architecture

```mermaid
flowchart LR
  U[Operator / funding operator / auditor] --> UI[React + TypeScript]
  UI --> Auth[Supabase Auth]
  Auth -->|Access and refresh tokens| UI
  UI -->|Bearer token over HTTPS| API[FastAPI verifies JWT and input]
  API -->|Transaction-local verified subject| DB[(PostgreSQL private schema)]
  DB --> RLS[FORCE RLS + permission scopes]
  RLS --> SQL[Posting functions + ordered locks]
  SQL --> J[Immutable balanced journal]
  J --> S[Transactional reconciliation summary]
  S --> UI
  DB -->|Restricted feature snapshot| ML[Independent advisory worker]
  ML -->|Score + version + timestamp| DB
```

## Entity relationships

```mermaid
erDiagram
  ACCOUNTS ||--o{ POSITIONS : holds
  ACCOUNTS ||--o{ TRADES : buyer_or_seller
  TRADES ||--o| BATCHES : settles_once
  ACCOUNTS o|--o{ BATCHES : receives_funding
  BATCHES ||--|{ ENTRIES : contains
  ACCOUNTS ||--o{ ENTRIES : posted_to
  TRADES ||--o{ ATTEMPTS : records
  BATCHES o|--o{ ATTEMPTS : successful_reference
  TRADES ||--o{ SCORES : predictions
  SECURITIES ||--o{ TRADES : identifies
  TRADES ||--o| TRADE_INTAKE : review_state
  TRADES ||--o{ TRADE_EVENTS : state_history
  TRADES ||--o| EXTERNAL_TRADES : upstream_reference
  TRADES o|--o{ INGESTION_LOG : received_as
  TRADES ||--o| SCORING_JOBS : queues
  ACCOUNTS ||--o{ JOURNAL_TOTALS : reconciles
  PERMISSIONS {
    uuid actor PK
    text permission PK
    uuid resource PK
  }
  REQUESTS {
    uuid actor PK
    text operation PK
    uuid request_id PK
    jsonb payload
    jsonb result
    timestamptz retired_at
  }
```

`permissions.resource` is a polymorphic account/trade scope, so it has no single-table
FK. Request keys are caller-and-operation scoped. Amounts are integer paise and
quantities are whole shares. Opening equity alone may carry negative balances.

## Database policy matrix

All business tables use ENABLE + FORCE RLS. The application login has no direct
business-table DML. I/U means internal INSERT/UPDATE through a checked function;
S means assigned-scope SELECT. DELETE is denied for all business roles.

| Table | Operator | Funding operator | Auditor |
|---|---|---|---|
| permissions | Own grants: S | Own grants: S | Own grants: S |
| trades | S / U: assigned settlement | S | S |
| accounts | S / U: trade parties | S / U: target and reserve internally | S |
| positions | S / I / U: trade parties | S | S |
| batches | S / I: settlement | S / I: funding | S |
| entries | S / I: authorized batch | S / I: authorized batch | S |
| attempts | S / I | S | S |
| scores | S | S | S |
| requests | Own authorized settlement | Own authorized funding | No business writes |
| journal_totals | S | S | S |
| securities | Reference catalogue: S | Reference catalogue: S | Reference catalogue: S |
| intake_settings | No direct access | No direct access | No direct access |
| creation_scopes | Own authorized pairs: S | Denied | Denied |
| creation_requests | Own replay via registration | Denied | Denied |
| scoring_jobs | Scoped status; retry | Scoped status | Scoped status |
| trade_intake | S / I: capture / U: validate and settle | S | S |
| trade_events | S / I: controlled state transitions | S | S |
| external_trades | Scoped dedup via intake function | Denied | Denied |
| ingestion_log | Own attempts and scoped accepted records | Scoped accepted records: S | Scoped accepted records: S |
| write_limits | Own operational counter | Own operational counter | Own operational counter |

Model and integrity functions use separate non-login roles. Scoring cannot settle
or fund. JWT subject comes from verification, never editable metadata. Database
credentials remain a trusted-server boundary. [Policy details](docs/DATABASE.md).

## Register executed trades

Manual capture simulates the upstream broker/exchange feed; TradeTrace handles the post-trade settlement workflow.

Operators with an explicitly provisioned account pair use **Register executed trade**.
Record an already-agreed trade for settlement. This does not place a market order.
The captured trade opens in the detail panel and advisory scoring is queued automatically.
Validate it before settlement. A resource shortfall moves it to FAILED; revalidate
after resolving it. At or above INR 5,00,000, a different operator must settle.
Use **Simulate incoming feed** or **Import CSV** to demonstrate deduplication and
per-row rejections. [Intake design, limits and interview notes](docs/INTAKE.md).
Try it: `python scripts/make_demo_csv.py` writes `samples/demo_trades.csv` with deadlines
valid for the next 48 hours (`--errors` adds two invalid rows).

Securities names are real for realism; prices and positions are simulated.
No real money, no live market data.
Scoring runs while the web service is awake, using a separate database credential;
paid cron stays disabled. Missing scoring never blocks settlement.

See [creation permissions, policy matrix, setup and queue design](docs/TRADE_CREATION.md).

## Demonstration

1. Register an executed INFY trade (10 shares at illustrative INR 1,000), or import a simulated feed. Validate it; advisory scoring runs independently.
2. Attempt a ₹10,000 trade with ₹8,000 available: record the ₹2,000 shortfall,
   leave the trade open, and post no transfer.
3. As funding operator, transfer ₹2,000 from the simulation reserve.
4. As operator, revalidate and retry: commit two cash entries and two securities entries atomically.
5. Replay the request: return the existing settlement reference.
6. As auditor, inspect the timeline and reconcile balances with the journal.

![Settlement desk](docs/screenshots/settlement-desk.png)

Screenshot supplied during the earlier local v2 demo; it is not evidence of a
public v3 deployment. The current interface also preserves sign-in on reload.

## Setup

Requires Python 3.12, Node 22, PostgreSQL 17 or Docker Desktop, and a Supabase Auth
project with asymmetric signing keys and three provisioned users. Disable public
signup for this internal demo. Keep all `.env` files out of Git.

```sh
python -m venv .venv
# Activate .venv, then:
pip install -r backend/requirements-dev.txt
cd frontend
npm ci
```

Copy `.env.example` to `.env` in the root and supply your own database passwords,
Supabase URL and publishable key. For a new local installation:

```sh
docker compose up --build -d db migrate api frontend
```

Bootstrap runs only on a fresh volume. The one-shot migration service applies
checksum-verified SQL before the API starts. Only that service receives an admin
connection. Existing installations run `python scripts/migrate.py` with a securely
provided `MIGRATION_DATABASE_URL`; never rerun bootstrap or delete their volume.

Seed an empty database using `python scripts/seed_demo.py` and your Auth UUIDs.
For extra scenarios, use `PYTHONPATH=backend python -m app.scenarios --operator UUID
--funder UUID --auditor UUID` with `ADMIN_DATABASE_URL`. It refuses duplicate funds
and adds ready, cash-short, share-short and overdue trades with balanced openings.

Without Docker, configure `DATABASE_URL` for `tt_app`, then run
`python scripts/run_api.py`. Copy `frontend/.env.example` to `frontend/.env` and
run `npm run dev` in frontend. Match the configured CORS origin exactly.
Sessions persist in sessionStorage per tab and refresh through Supabase. This is
JavaScript-accessible storage, so preventing XSS remains necessary.

## Tests and measured evidence

Set `TEST_DATABASE_URL` to a disposable admin database ending in `_test`. Tests
reset its private schema. Allow 150 connections for the 100-client benchmark;
put PostgreSQL 17 pg_dump/pg_restore on PATH.

```sh
PYTHONPATH=backend OMP_NUM_THREADS=2 python -m pytest backend/tests -q
python -m ruff check backend scripts --select E9,F63,F7,F82
cd frontend
npm test
npm run typecheck
npm run build
```

On PowerShell, set `$env:PYTHONPATH='backend'`, `$env:OMP_NUM_THREADS='2'` and the
test URL before pytest. Skipped database tests are not an acceptance pass.
CI runs lint, backend/database/migration/restore tests, frontend refresh tests,
TypeScript, production build and Docker builds.

- Baseline: **55 backend tests passed** before changes.
- Latest full regression: **132 passed, zero skipped**. Upgrade/scenario
  checks are recorded in [VALIDATION.md](VALIDATION.md).
- **100 simultaneous database clients:** 80 settlements, 20 shortfalls, zero
  overspends; 80 retries produced zero duplicate batches. Local elapsed 13.716 s,
  p95 13.155 s including connections. [Raw benchmark](docs/concurrency-results.json).
- **20,001-trade scoped query:** 3725.981 ms before vs 74.659 ms after replacing
  per-row permission lookups with hashed scope subplans. These are single local
  runs, not an SLA. [EXPLAIN ANALYZE plans](docs/query-plans.json).
- Actual backup/restore tests verify ledger reconciliation and safe request replay.

## Model

`synthetic-settlement-hgb-v3` uses cash/share coverage, time remaining, counterparty
history, log trade value and UTC hour. HGB trains on 2,868 synthetic rows; sigmoid
calibration uses 954 later rows; the 925-row test set reports AUC **0.8837** and
Brier **0.1337**. There is no real-settlement validation claim.

![Model diagnostics](docs/model/diagnostics.png)

[Model card and drift limitations](docs/model/README.md). The history feature
triggers a distribution-drift alert; extra features are not automatically useful.
Scores never authorize settlement. Hash verification precedes artifact loading;
old scores retain their original model versions.

## Design decisions and tradeoffs

- READ COMMITTED plus ordered row locks matches finite cash/share resources.
  Complete-transaction retries handle confirmed 40001/40P01 aborts; uncertain
  commits are resolved using the original idempotency key.
- Immutable triggers and deferred exact-leg/per-asset balance checks protect the
  journal. A trusted DBA can still alter schema or disable triggers.
- A synchronous summary accelerates reconciliation; full-journal recomputation
  remains an independent audit check.
- Retired keys retain tombstones to prevent delayed duplicate funding. The daily
  pg_cron retirement job is prepared inactive pending retention approval.
- Partitioning is deferred until measured retention/vacuum/query needs justify its
  global-key and foreign-key complexity.
- Paid scheduled scoring was declined. Its opt-in configuration is separate;
  settlement continues with scoring absent.

## Deployment and project evidence

[Render/Vercel instructions](docs/DEPLOYMENT.md) · [API operations](docs/API.md) ·
[Initial audit](docs/AUDIT.md) · [Threat model](docs/THREAT_MODEL.md) · [Resume bullets](docs/RESUME.md).
Live app: https://trade-trace-rahuls-projects-4c38ce0b.vercel.app

GitHub CI passed, including both Docker builds. Public HTTP, readiness and CORS
checks passed; fresh end-to-end role logins remain a manual release check.
Earlier workstation instructions are retained
in [legacy setup](docs/LEGACY_SETUP.md).
