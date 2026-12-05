# Baseline audit — 6 December 2026

Reviewed all application, SQL, tests, scripts, configuration and documentation;
generated datasets are inspected through their generator, schema, provenance and
validation tests rather than treated as source code. Baseline: 55 pytest tests
passed, zero skipped, 96.91 seconds on local PostgreSQL 17.7. No project files
were changed before the audit was reported. Git had no commits; 554a73c preserves
the starting implementation. These are local test results, not a hosted load test.

| Priority | Finding | Improvement |
|---|---|---|
| Critical | RLS enabled with no policies; owner bypass is the access path | FORCE RLS, scoped owner policies, isolated model/integrity roles |
| High | Ledger immutability depends on grants alone; empty batches not checked | Immutable triggers and deferred whole-batch validation |
| High | SQL bootstrap is not migration history | Atomic forward migrations, checksums, replay/drift tests |
| High | Two-session contention tested, no larger load/deadlock evidence | Reproducible contention and retry tests with measured results |
| Medium | Idempotency keys retained forever without lifecycle | Expire response payloads while retaining permanent key tombstones |
| Medium | No structured correlation logs/readiness endpoint | Safe structured events, request IDs, database readiness |
| Medium | Auth session lost on reload | Tab-scoped persistent sessions with refresh flow |
| Medium | Three-feature synthetic model, manual scoring | Additional point-in-time features, calibration, importance, drift and scheduler |
| Medium | CI/build present but no lint/migration checks/public deployment | Extend CI, Render/Vercel configuration, deployment verification |

Retain READ COMMITTED plus explicit ordered row locks for ordinary posting.
Do not add SERIALIZABLE everywhere: it creates extra retries without replacing
row locks or idempotency. Retry only transactions PostgreSQL conclusively aborted,
never an ambiguous commit. Partitioning is a measured-scale decision, not a resume
checkbox. Synthetic evaluation must remain explicitly labelled as synthetic.

Hosted upgrades must be tested locally first. Destructive migrations require the
owner's approval. Public hosting selected: Render API and Vercel frontend.
