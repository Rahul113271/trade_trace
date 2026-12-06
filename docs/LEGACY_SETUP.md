# TradeTrace

Database hardening work: see [baseline audit](docs/AUDIT.md) and
[RLS policy matrix and versioned migrations](docs/DATABASE.md).
The original hosted setup below describes the pre-upgrade environment; local
migration tests do not mean that hosted migrations have been applied.

Local full-stack starter for the simulated settlement workflow. Source lives in your
`tradetrance` project folder. React + TypeScript, Supabase Auth, FastAPI/Psycopg 3,
PostgreSQL posting functions, and an independently credentialed scikit-learn worker.
No live payments or brokerage integrations.

## Current hosted-demo setup (2 December 2026)

Supabase Auth, private business tables, dedicated database roles, verified database
TLS, and the local environment files are already configured on this workstation.
Use the Python environment containing `backend/requirements.txt`:

```powershell
python scripts/run_api.py
```

In a second terminal, run `npm run dev` from `frontend`, then open
http://localhost:5173. Sessions persist across reloads within each browser tab. Operator,
funding operator, and auditor use their existing assigned accounts.

After sign-in the operator opens Settlement desk, the funding operator opens
Funding desk with the top-up form first, and the auditor opens Reconciliation.
The sidebar shows the signed-in email and database-derived access capabilities.
Read-only users can also inspect Trade history. The shared trade scope means the
same trades can appear for all three users; write permissions remain different.
Dashboard loading uses a single database connection and a separate loading/error
state. A temporary read failure offers Refresh rather than showing empty balances
as if the account had no trades. Connection establishment retries once before any
SQL; uncertain writes retain their original request IDs.

The deployed local scoring configuration selects `synthetic-settlement-hgb-v2`.
Run `python scripts/run_scorer.py` from the root to score eligible open trades,
then use dashboard Refresh to update the selected trade's score history. The
worker runs separately; settlement remains available when it is stopped.
Trade B is already settled. Trade C — AI demo was added with separate history.
Check its deadline before scoring; expired/settled trades are not rescored.

For the corrected synthetic dataset and chronological model comparison, see
`data/README.md`. The older training instructions below describe the initial
logistic baseline; they are not required to use the active model. External real
datasets have been set aside at the user's request.

The following Docker instructions are for a fresh installation, not a request to
reinitialize the configured Supabase project.

## Start locally

Requires Docker Desktop with Linux containers, Node 22+, and Python 3.12.
The code also works with a separately installed PostgreSQL 17 database.

1. Copy `.env.example` to `.env`. Set three distinct local database passwords.
   URL-encode special characters when putting passwords in connection URLs.
2. Create a Supabase project and configure an asymmetric Auth signing key (ES256
   or RS256). Set `SUPABASE_URL`. Legacy HS256 tokens are deliberately unsupported.
   Create three email/password users: operator, funding operator, auditor. Copy their
   Auth user UUIDs. Disable public sign-up for this internal demo.
3. From the project root run:

   ```powershell
   docker compose up --build -d db api
   ```

4. Seed the empty database, substituting the three real Auth UUIDs:

   ```powershell
   docker compose exec -e ADMIN_DATABASE_URL=postgresql://postgres:YOUR_LOCAL_ADMIN_PASSWORD@db:5432/tradetrace api python -m app.seed --operator OPERATOR_UUID --funder FUNDER_UUID --auditor AUDITOR_UUID
   ```

   The admin connection is for this one-off provisioning command only. Do not add
   it to the API service environment. To avoid a password in shell history, set
   `ADMIN_DATABASE_URL` in the shell from your secret manager and use
   `docker compose exec -e ADMIN_DATABASE_URL api ...`.
   The seed refuses a nonempty database and gives Trade B a deadline 24 hours ahead.

5. Copy `frontend/.env.example` to `frontend/.env`, then set the same Supabase URL
   and the **publishable** key. Never use a service-role or secret key in React.

   ```powershell
   cd frontend
   npm ci
   npm run dev
   ```

   Open the printed localhost URL. The API defaults to localhost:8000.
   Allowed frontend origin defaults to http://localhost:5173; use this hostname
   consistently, or update `FRONTEND_ORIGIN` to match your browser origin.
   Without Auth configuration, the dashboard shows setup guidance and disables sign-in.

Database initialization scripts run only on a fresh Docker volume. Do not delete a
volume containing data you need. Schema changes require an explicit migration.
For hosted Supabase PostgreSQL, create the roles as an administrator, supply strong
passwords through a secure provisioning session, and run `database/10-schema.sql`.
The migration login must be able to `SET ROLE tt_owner`. The running API must use
`tt_app`, never `postgres`, `tt_owner`, or a Supabase service role.
Use the Supabase direct connection or session pooler, with verified TLS configured
for the chosen endpoint. Keep `private` out of exposed schemas; disable the Data API
if unused. The Docker defaults are loopback-only development settings, not deployment settings.

## Demo

1. Train and run the scoring worker before Trade B's deadline (below).
2. Sign in as operator. Attempt Trade B: it needs ₹10,000 and has ₹8,000.
   Its timeline should show a ₹2,000 shortfall and no settlement batch.
3. Sign out, then sign in as funding operator. Apply a ₹2,000 top-up to Meridian Capital.
4. Sign in as operator. Retry settlement. The database tests also issue simultaneous
   retries from independent connections; both must return the same batch reference.
5. Sign in as auditor. Check matching balances and a settlement batch with exactly
   two INR and two securities entries.

An HTTP 200 shortfall is a **committed failed attempt**, not a transfer.
Replay of that request ID returns the same shortfall even after funding. A new
attempt uses a new UUID. An uncertain network response must be retried using the
original UUID and exact inputs. The UI keeps actor-scoped pending IDs in sessionStorage
for retries and reloads in the same browser tab; successful responses clear them.
Do not create a fresh funding request to resolve an unknown
outcome without checking the existing batch first.

## Train and score

Install `backend/requirements.txt` in a Python 3.12 virtual environment.
From `backend`:

```powershell
$env:MODEL_PATH="../models/trade-risk.joblib"
python -m app.scoring train
```

The training script creates a deterministic synthetic dataset, performs a held-out
split, and writes a versioned model and JSON manifest with an AUC and SHA-256.
Copy that digest into the root `.env` as `MODEL_SHA256`.
From the project root, run `docker compose --profile scoring run --rm scorer`.
It scores up to 1,000 open trades with pre-deadline snapshots per invocation.

The model predicts **synthetic failure risk**. Synthetic evaluation is not evidence
of accuracy on real trades. This first version uses a separate one-shot Python
worker, rather than an HTTP scoring endpoint. It has only snapshot-read and
score-save grants. API startup and settlement never load the model or require the
worker. Only load reviewed joblib artifacts; a digest is useful only when its
expected value comes from a trusted deployment configuration.

## Tests

```powershell
cd backend
$env:TEST_DATABASE_URL="postgresql://postgres:TEST_PASSWORD@localhost:5432/tradetrace_test"
python -m pytest -q
```

Use an isolated test database ending in `_test`. The tests **drop and rebuild its
private schema** for every integration case. They require a test administrator.
Without `TEST_DATABASE_URL`, integration cases skip; that is not an acceptance pass.
The frontend build is `npm run build` in `frontend`. GitHub Actions runs both.

Tests exercise JWT signature/issuer/audience/expiry and algorithm rejection,
resource scope, role separation, failed attempts, same-key replay and conflict,
concurrent settlement, shared-balance overspending, forced rollback, direct ledger
write denial, scoring isolation, rate limiting, bounded inputs, CORS, and safe errors.
API tests use real locally signed test JWTs and a mocked JWKS lookup; live Supabase
sign-in and key rotation still need an environment-specific check.

## Backup restore rehearsal

Run `python scripts/restore_check.py` with `BACKUP_SOURCE_URL` and
`BACKUP_TARGET_URL`. The target must be a **new, empty database ending in
_restore_test**, on a cluster provisioned with `tt_owner`, `tt_app`, and
`tt_scorer`. Install matching PostgreSQL client tools (`pg_dump`, `pg_restore`)
on PATH. The script uses environment-based credentials, dumps only the private
schema, restores it, and checks balances and every batch. Keep backups encrypted
and apply retention controls before deploying.

## Security boundaries and remaining release work

- Auth identity comes from the verified token. Permissions come from private SQL
  grants, never user-editable Auth metadata.
- The API sets transaction-local `app.actor`. This is a **trusted-server boundary**:
  anyone possessing the app DB credential can impersonate an actor. Do not expose
  that credential, let browsers connect to PostgreSQL, or offer arbitrary SQL.
- Posting functions are SECURITY DEFINER, owned by a non-login owner with a fixed
  search path. Application roles have only scoped view access and explicit function
  execution grants. Cash is integer paise; securities are whole shares.
- Every posting path locks account UUIDs in order, then positions in order. There is
  one settlement batch per trade and a deferred per-asset balancing check.
- The database rate limiter is shared across API instances: 30 write attempts per
  user per minute. Deploy an edge/IP limit for unauthenticated traffic too.
- Auth tokens persist in sessionStorage, scoped to each tab, with automatic refresh
  and isolated auth broadcasts. Closing the tab ends that local persistence.
  Tokens, DB URLs, raw SQL errors, and request bodies are not
  written by application logging.
- Before public deployment: configure HTTPS/reverse proxy, CSP/security headers,
  secrets management, verified database TLS, real Supabase key rotation tests,
  live multi-role browser testing, dependency scanning, backup/restore rehearsal,
  operational monitoring, and load testing. This starter is not production-certified.
- Timeline UI displays the latest 50 records. API pagination is available. Funding
  batches and actors appear in reconciliation; the trade timeline currently lists
  settlement attempts and model scores.

## Useful optional integrations

**GitHub** is the most useful first plugin: repository access, pull requests, and
inspection of the included CI checks. The project works locally without it.
Consider a security-review integration after the repository is available, but keep
the test suite and independent review as release requirements. No LLM/API plugin is
needed for the local scikit-learn model.

Primary references used for the security implementation:
[Supabase signing keys](https://supabase.com/docs/guides/auth/signing-keys),
[JWT claims](https://supabase.com/docs/guides/auth/jwt-fields), and
[PostgreSQL SECURITY DEFINER guidance](https://www.postgresql.org/docs/current/sql-createfunction.html).

Frontend regression checks: `npm test` verifies tab isolation, reload restoration
and refresh-token rotation using the installed Supabase client with a simulated
Auth endpoint. `npm run build` verifies TypeScript and production assets. Storage
is accessible to page JavaScript, so this design still depends on preventing XSS;
it does not claim HttpOnly-cookie protection or revoke server sessions on tab close.
