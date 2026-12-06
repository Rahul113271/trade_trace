# Claim verification — 6 December 2026

## Runtime RLS

Connected using the configured API database credential: current_user and
session_user were tt_app. rolsuper=false, rolbypassrls=false, and membership in
 tt_owner=false. All 12 private tables have enabled and forced RLS. Eleven are
owned by tt_owner; the migration tracker is owned by postgres. The posting,
model and integrity owners also have no superuser or BYPASSRLS privileges.
SECURITY DEFINER is not automatically a bypass: these routine owners are subject
to FORCE RLS, and posting routines check the verified actor's resource permissions.

API source uses Psycopg with DATABASE_URL and public JWKS for token verification.
Render's configured environment names are DATABASE_URL, FRONTEND_ORIGIN and
SUPABASE_URL. No service-role API key is used by normal API requests.

## TRUNCATE

Hosted entries_immutable and batches_immutable are BEFORE UPDATE OR DELETE OR
TRUNCATE, FOR EACH STATEMENT triggers. tt_app has no TRUNCATE privilege on either
table. test_journal_immutable_even_for_admin already includes TRUNCATE entries;
its fixture is a disposable local database, never the hosted ledger.

## Summary contention benchmark

Re-ran the 100-worker test with all migrations including the synchronous summary
trigger enabled: 80 settlements, 20 shortfalls, zero overspends, and zero duplicate
batches after 80 successful-trade retries. Total 20.863 s; p50 11.609 s; p95 20.227 s.
See concurrency-summary-results.json. Earlier run: 13.716 s total.

Both account locks and journal_totals upserts serialize writers touching the same
account/asset. This is a correctness/throughput tradeoff: summaries remain consistent
with committed postings, but hot accounts queue. This is a local database-function
benchmark including connections, not API throughput. A single rerun does not isolate
summary cost; a controlled with/without comparison and lock-wait profiling would be
needed to attribute the difference. Do not claim the summary removes contention.

## Claims still gated

The 87 backend tests are one complete regression suite. Frontend coverage is limited.
ML remains advisory and trained/evaluated on synthetic data only. Three hosted role
password sign-ins plus an actual simulated settlement are still pending; HTTP 200
and a visible sign-in form do not establish that flow. Do not claim verified
end-to-end public deployment on the resume until this gate passes.

## Hosted operator checkpoint

Observed the real operator session on the canonical Vercel origin with scoped trades
and matched reconciliation. Added Trade D - hosted acceptance test (one ACME share,
INR 1,000) and submitted settlement through the browser. The API recorded an
INR 998.90 cash shortfall, left the trade open and posted no settlement batch.
Funding and auditor live sessions and the successful retry are still pending.
Render healthCheckPath is now /ready, saved in the dashboard and confirmed through
the service API. No paid service was enabled.
