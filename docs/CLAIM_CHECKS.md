> Update: 6 December 2026 live acceptance PASSED. Separate operator, funding
> operator and auditor password sign-ins succeeded on the canonical Vercel site.
> Funding posted INR 998.90; operator settled Trade D for INR 1,000 / one ACME.
> Auditor reconciliation and session restoration after reload passed.
> This supersedes the earlier pending live-test checkpoints below.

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

## Completed hosted flow and updated UI review

Independent hosted SQL confirmed exactly one Trade D settlement batch:
`6fc20ed4-170f-420d-acc3-8eab8f83c4aa`, two INR and two ACME entries,
each asset net zero, attributed to the operator. Funding batch
`70c01b06-7c34-4328-8f89-f20f5be2320a` has two INR entries, net zero,
attributed to the funding actor. Earlier shortfall attempt has no batch.
All seven account/asset checks displayed as matched in auditor reconciliation.
Auditor had no funding or settlement controls. Live forbidden HTTP requests were
not separately exercised in this pass; existing backend/SQL coverage is distinct.

UI reviewed against local commit 7e4b1ec: role navigation, Review selection,
funding, settlement animation, reconciliation and session reload worked.
No console errors captured. Three frontend tests, TypeScript and production
build passed again. No application code changes were necessary.
Source includes reduced-motion/mobile fallback and lazy 3D; these paths were
inspected, not exhaustively device-tested.

Performance caveat: main JS 607.93 KB / 184.59 KB gzip; lazy 3D JS 960.29 KB /
258.43 KB gzip. Vite warns about chunk sizes and ignored dependency 'use client'
directives. Measure slow-device performance before adding more animation.
This verifies the public simulated demo, not production readiness. ML remains
synthetic and advisory. Existing backend suite count remains 87, not cumulative.
