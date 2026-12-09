import json
import logging
import os
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime
from threading import Event, Lock, Thread
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel, ConfigDict, Field

from .auth import actor
from .config import settings
from .intake import MAX_ROWS, ingest_rows, parse_csv
from .observability import error_response, install
from .transactions import run_transaction

TRADE_SELECT = 'SELECT t.*, i.state AS intake_state, i.created_by, i.checker_required, i.validated_by, i.settled_by FROM private.trade_view t LEFT JOIN private.intake_view i ON i.trade_id=t.id'

_pool = None
_pool_url = None
_pool_lock = Lock()


def get_pool():
    """Optional shared connection pool, enabled by DB_POOL_MAX (default 0 = off).

    Every request-scoped setting uses SET LOCAL / set_config(..., true), so nothing
    leaks between requests that reuse a connection. prepare_threshold=None keeps
    this safe behind Supabase's transaction-mode pooler, which cannot hold
    server-side prepared statements.
    """
    global _pool, _pool_url
    size = int(os.getenv('DB_POOL_MAX', '0'))
    if size <= 0:
        return None
    url = settings().database_url
    if _pool is not None and _pool_url == url:
        return _pool
    with _pool_lock:  # only one thread builds and opens the pool; others wait for it
        if _pool is not None and _pool_url != url:
            close_pool()
        if _pool is None:
            pool = ConnectionPool(
                url,
                min_size=1,
                max_size=size,
                timeout=8,
                max_idle=300,
                max_lifetime=1800,
                kwargs={'row_factory': dict_row, 'connect_timeout': 5, 'prepare_threshold': None},
                check=ConnectionPool.check_connection,
                open=False,
                name='tradetrace',
            )
            pool.open()  # publish only after it is open
            _pool, _pool_url = pool, url
    return _pool


def close_pool():
    global _pool, _pool_url
    if _pool is not None:
        _pool.close()
    _pool = _pool_url = None


@asynccontextmanager
async def lifespan(app):
    from .jobs import worker_loop

    stop = Event()
    thread = None
    if os.getenv('SCORER_DATABASE_URL'):
        thread = Thread(target=worker_loop, args=(stop,), daemon=True, name='advisory-scorer')
        thread.start()
    yield
    stop.set()
    if thread:
        thread.join(timeout=2)
    close_pool()


app = FastAPI(
    lifespan=lifespan,
    title='TradeTrace settlement simulator',
    version='0.2.0',
    redoc_url=None,
    description='Simulated cash and whole-share settlement. Verified bearer identity and database scopes authorize every business request. Model scores are advisory.',
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings().frontend_origin],
    allow_methods=['GET', 'POST'],
    allow_headers=['Authorization', 'Content-Type'],
    expose_headers=['X-Request-ID'],
)
Actor = Annotated[UUID, Depends(actor)]
logger = logging.getLogger('tradetrace')


@app.middleware('http')
async def bounded_body(request: Request, call_next):
    # Stream and cap even when Content-Length is absent or dishonest.
    if request.method == 'POST':
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > (256 * 1024 if request.url.path in ('/trades/ingest', '/trades/import') else 4096):
                return error_response(request, 413, 'Request too large', 'body_too_large')
        request._body = bytes(body)
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.exception_handler(psycopg.Error)
async def database_error(request: Request, exc: psycopg.Error):
    # Never log SQL, parameters, URLs, credentials, or the exception message.
    logger.warning(
        json.dumps(
            {
                'event': 'database_request_failed',
                'request_id': getattr(request.state, 'request_id', None),
                'type': type(exc).__name__,
                'sqlstate': exc.sqlstate or 'unavailable',
            }
        )
    )
    code = {'42501': 403, '22023': 409, 'P0002': 404}.get(exc.sqlstate, 503)
    messages = {
        403: 'Permission denied',
        409: 'Request conflicts with current state or idempotency key',
        404: 'Resource not found',
        503: 'Request unavailable; retry with the same request ID',
    }
    safe = {
        'Validate the captured trade before settlement',
        'A different operator must settle this trade',
        'Buyer and seller must differ',
        'Quantity must be positive whole shares',
        'Price must be positive',
        'Deadline must be in the next 48 hours',
        'Security is not in the active reference catalogue',
        'Quantity must match the security lot size',
        'Price must match the illustrative tick size',
        'Price is outside the configured illustrative reference band',
        'Trade name is required',
    }
    if code in (403, 409) and exc.diag.message_primary in safe:
        messages[code] = exc.diag.message_primary
    if code == 503 and request.method == 'GET':
        messages[503] = 'Database temporarily unavailable. Your sign-in is valid; please refresh to try again.'
    return error_response(request, code, messages[code], 'database_' + str(code))


@app.exception_handler(PoolTimeout)
async def pool_exhausted(request: Request, exc: PoolTimeout):
    logger.warning(
        json.dumps({'event': 'connection_pool_timeout', 'request_id': getattr(request.state, 'request_id', None)})
    )
    return error_response(request, 503, 'Request unavailable; retry with the same request ID', 'database_503')


@contextmanager
def connection(user: UUID):
    pool = get_pool()
    if pool is not None:
        # The pool commits on success, rolls back on error and recycles the connection.
        with pool.connection() as conn:
            conn.execute("SELECT set_config('request.jwt.claim.sub', %s, true)", (str(user),))
            conn.execute("SELECT set_config('app.actor', %s, true)", (str(user),))
            conn.execute("SET LOCAL statement_timeout='10s'")
            conn.execute("SET LOCAL lock_timeout='5s'")
            yield conn
        return
    # Retry connection establishment only, before any SQL or business mutation.
    # Never automatically replay a transaction whose commit outcome is uncertain.
    for attempt in range(2):
        try:
            conn = psycopg.connect(settings().database_url, row_factory=dict_row, connect_timeout=5)
            break
        except psycopg.OperationalError as exc:
            if attempt or (exc.sqlstate and not exc.sqlstate.startswith('08') and exc.sqlstate != '53300'):
                raise
    with conn:
        conn.execute("SELECT set_config('request.jwt.claim.sub', %s, true)", (str(user),))
        conn.execute("SELECT set_config('app.actor', %s, true)", (str(user),))
        conn.execute("SET LOCAL statement_timeout='10s'")
        conn.execute("SET LOCAL lock_timeout='5s'")
        yield conn
    # Connection context commits before the caller returns success.


def limit_write(user: UUID):
    # Separate committed transaction: denied/failed writes still consume capacity.
    with connection(user) as conn:
        permitted = conn.execute('SELECT private.consume_write_limit() AS ok').fetchone()['ok']
    if not permitted:
        raise HTTPException(429, 'Write rate limit reached', headers={'Retry-After': '60'})


class Mutation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: UUID


class TradeRegistration(Mutation):
    label: str = Field(min_length=1, max_length=80)
    buyer: UUID
    seller: UUID
    symbol: str = Field(pattern=r'^[A-Z][A-Z0-9.]{0,15}$')
    quantity: int = Field(strict=True, gt=0, le=100_000_000)
    price_paise: int = Field(strict=True, gt=0, le=100_000_000)
    deadline: datetime
    external_trade_ref: str | None = Field(default=None, pattern=r'^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$')


class Funding(Mutation):
    amount_paise: int = Field(strict=True, gt=0, le=10_000_000_000)


@app.get('/health')
def health():
    return {'status': 'ok'}


@app.get('/ready', tags=['Operations'], summary='Check database availability')
def readiness():
    try:
        with psycopg.connect(settings().database_url, connect_timeout=3) as conn:
            conn.execute("SET LOCAL statement_timeout='2s'")
            conn.execute('SELECT 1').fetchone()
        return {'status': 'ready'}
    except psycopg.Error:
        return JSONResponse({'status': 'not_ready'}, status_code=503)


@app.get('/trade-options', tags=['Trades'])
def trade_options(user: Actor):
    with connection(user) as conn:
        options = conn.execute('SELECT private.creation_options() AS value').fetchone()['value']
        securities = conn.execute('SELECT * FROM private.security_options()').fetchall()
    return {'pairs': options, 'securities': securities}


@app.post('/trades', tags=['Trades'], summary='Register executed trade')
def register_executed_trade(body: TradeRegistration, user: Actor):
    if body.deadline.tzinfo is None:
        raise HTTPException(422, 'Deadline must include a timezone')
    limit_write(user)
    if body.external_trade_ref:
        payload = body.model_dump(mode='json', exclude={'request_id', 'external_trade_ref'})
        report = run_transaction(
            lambda: connection(user),
            lambda conn: ingest_rows(
                conn, [dict(row=1, source='MANUAL', external_trade_ref=body.external_trade_ref, trade=payload)]
            ),
        )
        row = report['results'][0]
        if row['status'] == 'rejected':
            raise HTTPException(409, row['error'])
        return {'trade_id': row['trade_id'], 'status': 'created'}
    return run_transaction(
        lambda: connection(user),
        lambda conn: conn.execute(
            'SELECT private.create_trade(%s,%s,%s,%s,%s,%s,%s,%s) AS result',
            (
                body.request_id,
                body.label,
                body.buyer,
                body.seller,
                body.symbol,
                body.quantity,
                body.price_paise,
                body.deadline,
            ),
        ).fetchone()['result'],
    )


class FeedRow(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source: str = Field(max_length=32)
    external_trade_ref: str = Field(max_length=80)
    trade: dict


class FeedBatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    trades: list[FeedRow] = Field(min_length=1, max_length=MAX_ROWS)
    atomic: bool = False


class CSVImport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    csv: str = Field(max_length=128 * 1024)
    atomic: bool = True


@app.post('/trades/ingest', tags=['Intake'], summary='Ingest simulated executed trades')
def ingest(body: FeedBatch, user: Actor):
    limit_write(user)
    rows = [dict(row=i + 1, **item.model_dump()) for i, item in enumerate(body.trades)]
    return run_transaction(lambda: connection(user), lambda conn: ingest_rows(conn, rows, body.atomic))


@app.post('/trades/import', tags=['Intake'], summary='Import executed-trade CSV with per-row results')
def import_csv(body: CSVImport, user: Actor):
    limit_write(user)
    try:
        rows = parse_csv(body.csv)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return run_transaction(lambda: connection(user), lambda conn: ingest_rows(conn, rows, body.atomic))


@app.get('/ingestion-log', tags=['Intake'])
def ingestion_log(user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)):
    with connection(user) as conn:
        return conn.execute(
            'SELECT * FROM private.ingestion_view ORDER BY received_at DESC,id DESC LIMIT %s OFFSET %s', (limit, offset)
        ).fetchall()


@app.post('/trades/{trade_id}/validate', tags=['Intake'], summary='Validate an executed trade before settlement')
def validate_trade(trade_id: UUID, body: Mutation, user: Actor):
    limit_write(user)
    return run_transaction(
        lambda: connection(user),
        lambda conn: conn.execute('SELECT private.validate_trade(%s) AS value', (trade_id,)).fetchone()['value'],
    )


@app.post('/trades/{trade_id}/score', tags=['Trades'], summary='Retry unavailable advisory scoring')
def retry_score(trade_id: UUID, body: Mutation, user: Actor):
    limit_write(user)
    with connection(user) as conn:
        conn.execute('SELECT private.retry_score(%s)', (trade_id,))
    return {'status': 'pending'}


@app.get('/trades')
def trades(user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)):
    with connection(user) as conn:
        result = conn.execute(TRADE_SELECT + ' ORDER BY t.deadline,t.id LIMIT %s OFFSET %s', (limit, offset)).fetchall()
    return result


@app.get('/dashboard')
def dashboard(user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)):
    # A single connection per dashboard load, instead of three parallel TLS
    # connections. Capabilities come from scoped database views, not email names.
    with connection(user) as conn:
        capabilities = conn.execute("""SELECT
            (EXISTS(SELECT 1 FROM private.trade_view WHERE can_settle) OR jsonb_array_length(private.creation_options())>0) AS can_settle,
            EXISTS(SELECT 1 FROM private.account_view WHERE can_fund) AS can_fund,
            (EXISTS(SELECT 1 FROM private.trade_view) OR EXISTS(SELECT 1 FROM private.account_view)) AS can_read""").fetchone()
        trades = conn.execute(TRADE_SELECT + ' ORDER BY t.deadline,t.id LIMIT %s OFFSET %s', (limit, offset)).fetchall()
        accounts = conn.execute(
            'SELECT * FROM private.account_view ORDER BY id LIMIT %s OFFSET %s', (limit, offset)
        ).fetchall()
        balances = conn.execute(
            'SELECT *,balance=journal_balance AS matches FROM private.reconciliation_view ORDER BY account_id,asset LIMIT %s OFFSET %s',
            (limit, offset),
        ).fetchall()
        batches = conn.execute(
            'SELECT * FROM private.batch_view ORDER BY created_at DESC,id LIMIT %s OFFSET %s', (limit, offset)
        ).fetchall()
    return {
        'actor_id': str(user),
        'capabilities': capabilities,
        'trades': trades,
        'accounts': accounts,
        'report': {'balances': balances, 'batches': batches},
    }


@app.get('/accounts')
def accounts(user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)):
    with connection(user) as conn:
        result = conn.execute(
            'SELECT * FROM private.account_view ORDER BY id LIMIT %s OFFSET %s', (limit, offset)
        ).fetchall()
    return result


@app.get('/trades/{trade_id}', tags=['Trades'])
def trade_detail(trade_id: UUID, user: Actor):
    with connection(user) as conn:
        conn.execute("SELECT private.require_permission('read',%s)", (trade_id,))
        result = conn.execute(TRADE_SELECT + ' WHERE t.id=%s', (trade_id,)).fetchone()
    if not result:
        raise HTTPException(404, 'Resource not found')
    return result


@app.get('/trades/{trade_id}/timeline')
def timeline(
    trade_id: UUID, user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)
):
    with connection(user) as conn:
        conn.execute("SELECT private.require_permission('read',%s)", (trade_id,))
        attempts = conn.execute(
            'SELECT * FROM private.timeline_view WHERE trade_id=%s ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s',
            (trade_id, limit, offset),
        ).fetchall()
        scores = conn.execute(
            'SELECT * FROM private.score_view WHERE trade_id=%s ORDER BY scored_at DESC,id DESC LIMIT %s OFFSET %s',
            (trade_id, limit, offset),
        ).fetchall()
        events = conn.execute(
            'SELECT * FROM private.event_view WHERE trade_id=%s ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s',
            (trade_id, limit, offset),
        ).fetchall()
        job = conn.execute('SELECT private.score_status(%s) AS value', (trade_id,)).fetchone()['value']
    if job['status'] == 'pending' and not os.getenv('SCORER_DATABASE_URL'):
        job = dict(status='unavailable', reason='Scoring worker is not configured; job remains queued')
    return {'attempts': attempts, 'scores': scores, 'scoring': job, 'events': events}


@app.post('/trades/{trade_id}/settle')
def settle(trade_id: UUID, body: Mutation, user: Actor):
    limit_write(user)

    def post(conn):
        conn.execute("SELECT private.require_permission('settle',%s)", (trade_id,))
        return conn.execute('SELECT private.settle(%s,%s) AS result', (trade_id, body.request_id)).fetchone()['result']

    return run_transaction(lambda: connection(user), post)


@app.post('/accounts/{account_id}/top-ups')
def top_up(account_id: UUID, body: Funding, user: Actor):
    limit_write(user)

    def post(conn):
        conn.execute("SELECT private.require_permission('fund',%s)", (account_id,))
        return conn.execute(
            'SELECT private.top_up(%s,%s,%s) AS result', (account_id, body.amount_paise, body.request_id)
        ).fetchone()['result']

    return run_transaction(lambda: connection(user), post)


@app.get('/reconciliation')
def reconciliation(user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)):
    with connection(user) as conn:
        balances = conn.execute(
            'SELECT *,balance=journal_balance AS matches FROM private.reconciliation_view ORDER BY account_id,asset LIMIT %s OFFSET %s',
            (limit, offset),
        ).fetchall()
        batches = conn.execute(
            'SELECT * FROM private.batch_view ORDER BY created_at DESC,id LIMIT %s OFFSET %s', (limit, offset)
        ).fetchall()
    return {'balances': balances, 'batches': batches}


# Last added middleware runs outermost, including on validation/body-limit errors.
install(app)
