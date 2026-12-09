> Update: 6 December 2026 live acceptance PASSED. Separate operator, funding
> operator and auditor password sign-ins succeeded on the canonical Vercel site.
> Funding posted INR 998.90; operator settled Trade D for INR 1,000 / one ACME.
> Auditor reconciliation and session restoration after reload passed.
> This supersedes the earlier pending live-test checkpoints below.

# Render + Vercel release

## Live release — 6 December 2026

- Frontend: https://trade-trace-rahuls-projects-4c38ce0b.vercel.app
- API: https://tradetrace-api-safm.onrender.com
- API documentation: https://tradetrace-api-safm.onrender.com/docs
- Verified source: `ca8429986b8e897b9b8f59179407ac7779a24791`.
- Vercel production build READY, Node 22, Vite, approximately 12.7 seconds.
- Render Docker service live on the free plan in Singapore. Paid scoring cron is absent.
- Public smoke checks: frontend/health/ready/docs 200; missing and invalid bearer
  tokens 401; canonical frontend CORS preflight 200; untrusted origin preflight 400.
- The sign-in screen rendered in a real browser. Fresh password sign-ins and a
  complete settlement cycle on the public deployment still need operator testing.
- No application-level error logs were returned by the post-deploy Render scan.
  Persistent external log drains and ongoing alerting have not been configured.
- Use the canonical frontend URL above: backend CORS accepts that exact origin.
  Other Vercel aliases are not authorized API origins.
- Render healthCheckPath is configured to `/ready`, verified through the service API.
  The endpoint itself passed a live database check.
- Confirm Supabase Auth site/redirect URL settings for the canonical frontend before
  enabling email confirmation/recovery flows. Existing email/password login does
  not require an external OAuth redirect.

## Reproduce the deployment

1. Push the reviewed commits to an empty GitHub repository. No `.env`, connection
   passwords or secret API keys belong in Git. The committed model is synthetic
   and intentionally versioned; its SHA-256 is pinned in `render.scoring.optional.yaml`.
2. Apply forward migrations to a restored copy, run security/reconciliation tests,
   then apply to Supabase using the migration administrator. Runtime services must
   never have that credential. Preserve the existing six demo batches.
3. Import `render.yaml` as a Render Blueprint. It creates only the free API.
   The owner declined paid scoring cron. `render.scoring.optional.yaml` is retained
   as an opt-in reference and must not be imported for this deployment.
4. Set API secrets: `DATABASE_URL` for **tt_app**, `SUPABASE_URL`, and
   `FRONTEND_ORIGIN` equal to the exact Vercel HTTPS origin. Use the session pooler
   and verified TLS (`sslmode=verify-full`, CA path `/app/certs/supabase-ca.crt`).
   Set only **SCORER_DATABASE_URL** for the cron; it must use **tt_scorer**.
5. Import the same repository into Vercel with Root Directory `frontend`.
   Set `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`, and `VITE_API_URL`
   to the Render HTTPS API origin. These are browser-visible values. Set the
   Supabase Auth site/redirect URL allowlist to the actual frontend origin.
6. Verify `/health`, `/ready`, `/docs`, all three role logins, refresh after reload,
   scoped reads, denied writes, and one complete settlement/reconciliation cycle.
   Verify the scoring job's log/history if enabled. Capture actual public URLs.

Vercel CSP permits the selected Supabase/Render origins. Tighten wildcards to the
actual project hosts after deployment; update `connect-src` if using custom domains.
Keep server and browser secrets separate. Configure provider edge limits and log
retention; the application already limits authenticated writes in PostgreSQL.

## Local containers

From an empty local database: copy `.env.example` to `.env`, provide three database
passwords, the Auth project URL and publishable key, then:

```sh
docker compose up --build -d db migrate api frontend
docker compose --profile scoring run --rm scorer
```

`migrate` is a one-shot administrator job; API/scorer images receive only their own
runtime credentials. Seed using the existing `scripts/seed_demo.py` with the three
verified Auth UUIDs. Initialization never deletes an existing volume. Existing
databases receive only pending checked migrations.

## Retention job

When pg_cron is available, a daily 03:15 UTC request-retirement job is created
**inactive**. Activation is a separate retention approval: it clears old response
payloads after 30 days while keeping permanent key/payload tombstones. Expired
keys cannot be replayed into new funding. The local embedded server lacks pg_cron,
so the function is tested there but scheduling is an environment check.

## Current external requirements

- Repository: https://github.com/Rahul113271/trade_trace; verify push and CI results.
- Render/Vercel are connected and runtime configuration is applied; preserve least-privilege credentials.
- Paid scoring cron remains disabled by request. Retention activation requires separate approval.
- Supabase [leaked-password protection](https://supabase.com/docs/guides/auth/password-security#password-strength-and-leaked-password-protection), currently reported disabled.

References: [Render Blueprint](https://render.com/docs/blueprint-spec),
[Render cron](https://render.com/docs/cronjobs),
[Vercel configuration](https://vercel.com/docs/project-configuration).

## Interview demo checklist

Open the site about five minutes before a demo and visit the API `/ready` endpoint
until it returns 200. The free Render service may sleep and take 30+ seconds to
wake up; the initial launch health request timed out before readiness succeeded.
Do not describe this as an always-on production service. Verify all three real
role logins and a full settlement before claiming end-to-end hosted readiness.

## Connection pooling (optional)

Set `DB_POOL_MAX` (for example `5`) on the API service to reuse database connections instead of
opening a new TLS connection per request. Leave it unset or `0` to keep one connection per request.
Request identity and timeouts are transaction-local, so nothing carries over between pooled requests,
and prepared statements are disabled so the pool is safe behind Supabase's transaction-mode pooler.
Keep the value below the database's connection limit, divided by the number of API instances.
If every pooled connection is busy for 8 seconds, requests return 503 and can be retried with the same request ID.
