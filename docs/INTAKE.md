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
