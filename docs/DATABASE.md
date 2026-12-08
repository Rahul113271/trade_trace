# Database access and migrations

## Policy matrix

All business tables use ENABLE and FORCE ROW LEVEL SECURITY. `tt_app` has no
direct table permissions. Users reach scoped views and approved posting functions.
The non-login, non-BYPASSRLS owner is itself constrained by the following policies.
Roles describe permissions in `private.permissions`, not email strings or editable
user metadata. S = scoped SELECT; I/U = internal INSERT/UPDATE through a function;
dash = deny. DELETE is denied for every business role.

| Table | Operator | Funding operator | Auditor |
|---|---|---|---|
| permissions | S: own grants | S: own grants | S: own grants |
| trades | S / U: assigned settlement | S: assigned reads | S: assigned reads |
| accounts | S / U: assigned trade parties | S / U: funded target and reserve internally | S |
| positions | S / I / U: assigned trade parties | S | S |
| batches | S / I: assigned settlement | S / I: authorized funding | S |
| entries | S / I: authorized batch | S / I: authorized batch | S |
| attempts | S / I: assigned settlement | S | S |
| scores | S | S | S |
| requests | S / I / U: own authorized settlement | S / I / U: own authorized funding | No business writes |
| write_limits | Own counter via limiter only | Own counter via limiter only | Own counter via limiter only |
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

The limiter is operational bookkeeping; a denied write still consumes rate capacity.
It does not give auditors business-write permission. Views can be narrower than
internal policies: reserve access needed for posting is not exposed to a funder
without an explicit read grant. Registration functions create scoped trades and grants. There is no direct-table
write access, permission editor, trade deletion or posted-ledger mutation API.

`tt_model` owns the feature view and score-save function, with SELECT on feature
source tables and INSERT on scores only. `tt_scorer` can only use that view/function.
`tt_integrity` owns the deferred balance checker and can read the complete journal,
so checking cannot accidentally sum only the caller's visible side of a transfer.
Neither system role has LOGIN, BYPASSRLS, or permission to move cash/shares.

FastAPI verifies JWT signatures/issuer/audience/expiry, then sets transaction-local
`request.jwt.claim.sub`. `private.actor_id()` reads that verified subject (legacy
`app.actor` fallback supports existing deployments). `(select private.actor_id())`
is the init-plan form corresponding to `(select auth.uid())`; the private helper
keeps a standalone PostgreSQL install independent of Supabase's auth schema.
Never forward arbitrary client claims into these settings. Database credentials
remain a trusted-server boundary: a holder of them can set session claims.

Example policy (full executable SQL is in supabase/migrations):

```sql
CREATE POLICY attempt_post ON private.attempts FOR INSERT TO tt_owner
WITH CHECK(actor=(select private.actor_id())
           AND private.allowed('settle',trade_id));
```

The permissions primary key covers actor/permission/resource lookups. Buyer/seller,
batch-account and existing journal/position indexes support policy joins.

## Versioned upgrades

`database/10-schema.sql` is the frozen original bootstrap for an empty database.
After bootstrap, run `python scripts/migrate.py` with `MIGRATION_DATABASE_URL`
provided securely to a migration administrator. Existing installations run only
the migration runner; never rerun bootstrap or delete their data/volumes.
SQL files are forward-only, applied under an advisory transaction lock, and
recorded with normalized SHA-256 checksums in `private.schema_migrations`.
Edited/missing applied files cause failure. A failed upgrade rolls back atomically.
Keep backups and test an upgrade on a restored copy before applying it to hosting.

No down migration silently drops data. A destructive change requires explicit
owner approval. Restore rehearsals must provision `tt_owner`, `tt_app`,
`tt_scorer`, `tt_model`, and `tt_integrity` on the target cluster first.

## Evidence

## Ledger integrity and retention

The integrity migration adds batch-shape, outcome, asset and metadata constraints;
the existing unique trade batch plus a unique successful attempt prevent duplicate
settlement records. Journal/batch UPDATE, DELETE and TRUNCATE are rejected by
triggers, even for ordinary administrator DML. An administrator able to disable
triggers or change schema remains trusted; this is not protection against a DBA.

Entries can be inserted only in the batch's creating transaction (`xid8`). Deferred
checks validate nonempty per-asset zero sums and the four exact settlement legs.
Opening equity is deliberately permitted to be negative; client balances and
positions are not. Correct mistakes with new compensating batches, not history edits.

`private.retire_requests()` is administrator-only. Run daily using a maintenance
scheduler: it clears responses older than 30 days and marks keys retired, retaining
actor/operation/key/payload. Replays of a retired key return a conflict and never
post again. Inspect the original batch before initiating a genuinely new request.
This trades small permanent tombstones for protection against delayed retries.

Account/trade versions increment in database triggers. They support compare-and-swap
edits (`UPDATE ... WHERE version=:expected`); posting continues to use row locks.
No trade-edit API is currently exposed, so no artificial version field is required
from settlement clients. `test_integrity.py` covers immutability, deferred rejection,
closed batches, key retirement without duplicate funding, and stale-version updates.

## Test evidence

## Isolation and concurrency

Posting uses READ COMMITTED plus locks acquired in this order: own request key,
trade row (settlement only), ascending account UUIDs, then ascending position keys.
Funds are checked after locks, not from the dashboard snapshot. A unique settlement
batch is the final duplicate-posting guard. This explicit resource model does not
need SERIALIZABLE for each posting. Cross-row decisions without a locked resource
would need SERIALIZABLE or an additional serialization lock.

`run_transaction` retries complete transactions at most three times, with jitter,
only on PostgreSQL 40001 (serialization failure) or 40P01 (deadlock victim). The
same callback/input/request UUID is replayed after rollback; external side effects
are forbidden inside it. Connection loss at commit is not retried automatically.
The original request ID remains the client's recovery mechanism.

`test_transactions.py` forces a real SERIALIZABLE read/write conflict and proves
both edits survive after a complete retry. `test_concurrency.py` deliberately
reverses locks to demonstrate PostgreSQL deadlock detection, then exercises the
production ordered posting path with 100 concurrent clients and shared balances.
Allow at least 110 connections on the isolated benchmark server. This is a database
stress test; HTTP requests remain subject to the 30-write/minute actor limit.

See [recorded local benchmark](concurrency-results.json). Timing includes connection
establishment and is hardware-dependent; it is not a production capacity claim.

## Query plans and reconciliation strategy

On 20,001 trades the same scoped first-page query took **3725.981 ms before** and
**74.659 ms after** replacing per-row permission-function calls with hashed scope
subplans. These are single local runs, not percentile/SLA measurements. Full
`EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` output is in [query-plans.json](query-plans.json).
Reproduce with `PLAN_OUTPUT=docs/query-plans.json` and `test_reconciliation.py`.
The test also checks that both plans return 50 rows; security regressions are
checked separately. No planner flags are forced.

```sql
-- Before: per-row private.allowed('read', t.id).
-- After: one scope-set evaluation, backed by permissions(actor,permission,resource).
WHERE t.id IN (SELECT private.scope_resources('read'))
```

A deadline index was experimentally rejected: it did not improve the protected
view's plan. Existing permission/trade/entry indexes and new buyer/seller/account
join indexes are retained. Do not add indexes solely to make the diagram larger.

`journal_totals(account_id,asset)` is an incrementally maintained summary table.
An INSERT trigger updates it in the posting transaction; failed transactions roll
it back. The dashboard joins the small summary instead of repeatedly summing
entries. There is no asynchronous refresh window. Full-journal reconciliation
remains the independent audit/restore check. Rebuilding the summary is an explicit
maintenance operation on a restored copy first, not an unprotected user endpoint.

Date partitioning is deferred. This demo has neither retention-driven deletions
nor enough measured journal volume to justify it. Partitioning entries by date
would require redesigning the global entry key and batch references, and would
not help the principal account/asset and batch lookups by itself. Revisit when
measured table size, vacuum cost and time-bounded queries justify that migration.

`backend/tests/test_rls.py` verifies FORCE on every table, outsider isolation even
under SET ROLE tt_owner, cross-user access denial, auditor write denial, forged
actor rejection, JWT-subject precedence and migration checksum protection.
Existing posting tests retain direct-DML denial and scoring-role isolation checks.

References: [PostgreSQL row security](https://www.postgresql.org/docs/17/ddl-rowsecurity.html),
[Supabase RLS init-plan guidance](https://supabase.com/docs/guides/observability/advisors?queryGroups=lint&lint=0003_auth_rls_initplan).
