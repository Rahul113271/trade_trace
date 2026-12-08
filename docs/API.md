# API operations

`/health` is process liveness; `/ready` checks database connectivity with bounded
timeouts. Neither requires credentials nor reports connection details. Model
availability does not determine settlement readiness. Interactive bearer-auth
documentation is at `/docs`; `/openapi.json` describes the API.

Every response has a generated `X-Request-ID`. JSON request events contain only
request ID, method, route template, status and elapsed milliseconds. Database
events include exception class/SQLSTATE, never SQL, credentials, input values or
exception messages. Access logs remain disabled. Validation failures return a
safe message without echoing submitted values.

```json
{"detail":"Invalid request input","error":{"code":"invalid_input","request_id":"..."}}
```

Request IDs correlate diagnostics; mutation `request_id` UUIDs are separate
idempotency keys. Existing strict integer-paise validation, forbidden extra fields,
4096-byte ordinary mutation bodies, bounded pagination and explicit CORS remain in force.
The database rate limiter is shared across replicas (30 writes/actor/minute,
including denied attempts). Add provider edge/IP throttling before a public launch;
an in-process counter would not protect a multi-instance service reliably.

`test_observability.py` covers ID correlation, log/input redaction, error metadata,
readiness failure independent of liveness, and authenticated OpenAPI declarations.


## Executed-trade intake

GET /trade-options returns authorized account pairs and active securities.
POST /trades registers an executed trade; POST /trades/{id}/validate explicitly
reviews it before settlement. GET /trades/{id}/timeline includes lifecycle events.
POST /trades/ingest accepts {"trades":[{"source":"BROKER_SIM",
"external_trade_ref":"broker-123","trade":{...}}],"atomic":false}.
POST /trades/import accepts {"csv":"source,external_trade_ref,...\n...","atomic":true}.
GET /ingestion-log returns the caller's scoped reports with bounded pagination.

Both batch routes allow up to 200 records and 256 KiB HTTP bodies. CSV content is
limited to 128 KiB. Per-row rejection is represented in the response report even
when HTTP status is 200. Manual conflicting references return 409. See INTAKE.md
for exact headers, lifecycle, duplicate behavior and the four-eyes policy.
