# Threat model

Scope: the simulator as documented in [DATABASE.md](DATABASE.md) and the README.
No real money, exchange or brokerage is connected. Each row below names the threat,
the control that addresses it, and what remains.

## Actors and trust boundaries

| Actor | Trusted to | Not trusted to |
|---|---|---|
| Operator / funding operator / auditor (browser) | Act within granted scopes | Choose their own identity, accounts or amounts outside scope |
| FastAPI server | Verify the JWT and pass the verified subject to the database | Hold business-table DML rights |
| PostgreSQL | Enforce permissions, balance and immutability | n/a (final authority) |
| ML scoring worker | Write advisory scores | Settle, fund or read beyond a feature snapshot |
| Database administrator | Everything | n/a (see residual risk) |

## Threats, controls and residual risk

| # | Threat | Control | Residual risk |
|---|---|---|---|
| 1 | A user reads or changes another party's trades or accounts | ENABLE + FORCE RLS on all business tables; permission scopes per actor and resource; the application login has no direct business-table DML | Trusted-server database credentials are a boundary: leaking them bypasses the API |
| 2 | Forged identity or editable metadata used as the user ID | JWT subject comes from verification, never from editable user metadata | Depends on Supabase Auth key handling |
| 3 | Journal rewritten to hide a movement | Immutable triggers reject UPDATE, DELETE and TRUNCATE on journal and batches; deferred checks enforce exact legs and per-asset balance | A DBA can alter schema or disable triggers |
| 4 | Double settlement or double funding from retries | Durable idempotency keys; retired keys keep tombstones; complete-transaction retries on 40001/40P01; uncertain commits resolved with the original key | Tombstone retention policy is pending approval |
| 5 | Race conditions on the same cash/share resources | Ordered row locks under READ COMMITTED; a 100-request concurrency test | Not load-tested beyond that |
| 6 | Duplicate or conflicting upstream trades | (source, external_trade_ref) is globally unique; advisory lock serializes concurrent copies; changed details are rejected | Simulated feed only |
| 7 | Malformed or oversized CSV and feed input | 128 KiB / 200-row CSV limit, 256 KiB body limit, strict parsing, NUL rejection; atomic mode rolls everything back and keeps a rejection report | None known |
| 8 | Unauthorised intake | Funding operators and auditors cannot register or ingest; the account pair is checked server-side, independent of dropdowns | None known |
| 9 | One person validates and settles a large trade | Trades at or above INR 5,00,000 require a different operator to settle | Smaller trades can be settled by the validating operator |
| 10 | Risk model blocks or corrupts settlement | Scoring is advisory and uses separate non-login roles; settlement continues when scoring is unavailable | Model is trained on synthetic data; scores are not evidence of real risk |
| 11 | Abuse of write endpoints | Per-actor write limits; request-ID and body-size checks | Not a substitute for a WAF or rate limiting at the edge |

## Out of scope

Real settlement cycles (T+1, netting), exchange or clearing-house integration, market
data, regulatory reporting, and denial-of-service resistance.
