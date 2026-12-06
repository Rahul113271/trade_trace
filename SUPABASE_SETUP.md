# Supabase hardening update — 6 December 2026

The five versioned migrations under `supabase/migrations` are now applied to the
hosted project. All 12 private tables enforce FORCE RLS. Existing six batches and
19 entries were preserved and reconcile. Model/integrity routines use separate
NOLOGIN roles; runtime users retain only approved views/functions. The retention
cron is created inactive. See README for the current policy matrix and
VALIDATION.md for checks. Earlier setup notes below describe the original schema.

# Supabase setup status

Project: tradetrace (gnljpkjkqtwznmghzhwa)

Applied on 1 December 2026:

- tradetrace_private_settlement_schema: private schema, tables, functions, views,
  indexes, deny-by-default table RLS, and dedicated tt_app / tt_scorer login roles.
- tradetrace_admin_role_verification: permits the migration administrator to
  explicitly assume the application roles for validation, without inheriting them.
- Seeded Trade B, opening journals, and 13 resource-specific permission grants for
  the three user UUIDs confirmed by the owner. Each Auth user's email was confirmed.

The dedicated database passwords are stored only in the ignored root .env. They
are different from the Supabase project administrator password and Auth passwords.
Supabase secret API keys are not required for this configuration.

## Hosted verification

A transaction using SET LOCAL ROLE tt_app verified the cash shortfall, funding
permission, original-request replay, settlement replay, exactly two cash and two
securities entries, matching journal balances, and auditor write denial. Deferred
balance constraints were evaluated. The transaction was rolled back afterward.
That was the state immediately after initial provisioning. On December 2, Trade B
was verified settled after the user's demo. Trade C â€” AI demo was subsequently
created with matching read/settle scope and a separate pre-deadline HGB-v2 score.

Privilege inspection confirmed no direct ledger insertion by tt_app, no settlement
execution by tt_scorer, and no private-schema usage by anon or authenticated.

Supabase's security advisor reported informational notices for the ten private
tables having RLS enabled with no policies. This is intentional deny-by-default
access: scoped owner-controlled views and posting functions are the server API.
The advisor also reported leaked-password protection disabled. Review this before
production: https://supabase.com/docs/guides/auth/password-security#password-strength-and-leaked-password-protection

## Hosted connection verified

The backend and scorer connect to aws-1-ap-northeast-1.pooler.supabase.com:5432
as tt_app.<project-ref> and tt_scorer.<project-ref>, respectively. Both logins were
verified using sslmode=verify-full and certs/supabase-ca.crt from the official
Supabase dashboard certificate source. Connection strings are stored in the ignored
root .env. Do not use postgres for normal business requests or expose these strings
to React. The direct IPv6 endpoint was not usable from this Python environment.

DATABASE_URL and SCORER_DATABASE_URL are configured. Start the backend with
`python scripts/run_api.py` using a Python 3.12 environment containing
backend/requirements.txt. Start the frontend with `npm run dev` from frontend and
use http://localhost:5173 consistently with the configured CORS origin.

The local API health endpoint returned OK, unauthenticated trade access returned
401, the configured frontend origin passed CORS preflight, and the dashboard server
returned HTTP 200. The separately credentialed worker saved a pre-deadline model
score for Trade B. Run it again with `python scripts/run_scorer.py` if required.

Live password sign-in and browser visual testing still require a user check.
Do not paste passwords or secret keys into chat.
