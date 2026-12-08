# Executed-trade intake

## Audit and implementation plan

The existing settlement engine already locks balances consistently, enforces
balanced append-only posting, scopes access and retains idempotency records.
Intake, however, has no upstream identity, security master, review stage or
four-eyes control. A seller position is currently used as the security catalogue.
The UI calls registration creation, which suggests market-order execution.

1. Add a security master, captured-trade lifecycle, events and external references
   using an additive migration. Preserve historical postings and old request keys.
2. Implement actor-scoped, logged ingestion and bounded CSV parsing, including
   atomic and partial modes. Never infer authorization from supplied account IDs.
3. Keep the current design and expose registration, feed, CSV and validation.
4. Test database boundaries, retries, concurrency, rollback and UI helpers; record
   measured results and decisions here before release.

Manual capture simulates the upstream broker/exchange feed; TradeTrace handles
the post-trade settlement workflow. It never places a market order.

Securities names are real for realism; prices and positions are simulated.
No real money, no live market data. ISINs remain NULL; indices are not shares.

The four-eyes threshold is initially INR 5,00,000 (inclusive), frozen on capture.
All new trades require explicit validation. Historical trades are not retroactively
changed or relabelled as having passed a review that never occurred.


## Implemented workflow

Register executed trade -> CAPTURED -> Validate -> VALIDATED -> Settle.
An insufficient-resource attempt records FAILED without posting. Fund the buyer,
validate again, and retry settlement. Successful posting records SETTLED.
Registration records an already-agreed transaction; neither operator buys shares
personally nor sends a market order. Buyer and seller are scoped client accounts.

The companion trade_intake table preserves the original open/settled settlement
status for compatibility. Old trades retain their actual history. New trades have
immutable actor/timestamp events. Cancellation is intentionally omitted until its
permissions and reversal policy are defined; posted entries cannot be cancelled.

## Intake and duplicate handling

Manual registration uses POST /trades. Broker simulation uses POST /trades/ingest;
CSV uses POST /trades/import with UTF-8 CSV text in a JSON envelope. The server
checks authorized account pairs independently of dropdowns. Funding operators and
auditors cannot register or ingest trades.

(source, external_trade_ref) is globally unique. Identical normalized details
return the existing trade only when the caller can read it; changed details are
rejected. An advisory transaction lock serializes concurrent copies. Ingestion
records received and accepted/duplicate/rejected outcomes. Request IDs remain
separate from external references and diagnostic HTTP request IDs.

CSV headers: source,external_trade_ref,label,buyer,seller,symbol,quantity,price_paise,deadline.
Prices are integer paise and deadlines are ISO timestamps with an offset. Files
are limited to 128 KiB and 200 records; ingestion HTTP bodies to 256 KiB. Atomic
mode rolls back all new trades when any row fails, then retains failure reports.
Partial mode accepts valid rows independently. Reports include row, field and safe
reason; batch endpoints return HTTP 200 with per-row outcomes, not blanket success.

## Security master and review

Thirteen real Indian equity symbols are used with illustrative reference prices,
lot sizes and tick sizes. These values are demo configuration, not a verified
exchange security master or live price feed. ISINs remain NULL. Indices such as
NIFTY50 are rejected. Current price-band validation is +/-20%, with lot/tick checks
in PostgreSQL as well as the form. Historical ACME postings remain unchanged.

At capture, trades worth at least INR 500,000 require a different authorized
operator to settle. This decision is frozen on the trade even if configuration
later changes. Validation does not replace settlement-time cash/share locks.
The application cannot bypass the rule by directly invoking the posting routine.

## Provisioning and migrations

- 20261207134424_executed_trade_intake.sql adds the catalogue, lifecycle,
  references, logs, policies and controlled routines.
- 20261208063723_intake_demo_provisioning.sql maps the approved second Auth user
  only when that exact identity and expected demo accounts exist. It adds one
  balanced opening inventory batch, protected against replay. The zero UUID actor
  identifies this migration-system posting, not a human operator.

For a fresh database, configure DEMO_OPERATOR_UID, DEMO_CHECKER_UID,
DEMO_FUNDER_UID and DEMO_AUDITOR_UID as four distinct Supabase Auth user IDs, then
run scripts/seed_demo.py using a private ADMIN_DATABASE_URL. Never use the
administrator connection for the running API. Standalone test databases have no
Auth users and skip the hosted-specific provisioning block.

## Model and operational tradeoffs

Scoring remains asynchronous and advisory. The existing synthetic-data model is
unchanged: adding a symbol feature without demonstrated held-out improvement
would create an unsupported claim. Paid scoring cron remains disabled. The free
web-service worker processes queued scores while awake and resumes after startup.

The feed simulator deliberately sends three valid rows, one duplicate, one invalid
price and one index. A local browser run produced 3 accepted / 1 duplicate / 2
rejected; replay produced 0 accepted / 4 duplicates / 2 rejected. This is local
browser evidence, not a claim of hosted acceptance.
