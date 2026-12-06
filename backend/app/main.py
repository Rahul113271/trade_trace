from contextlib import contextmanager
import logging
from typing import Annotated
from uuid import UUID
import psycopg
from psycopg.rows import dict_row
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from .auth import actor
from .config import settings
from .transactions import run_transaction

app = FastAPI(title='TradeTrace', version='0.1.0', docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=[settings().frontend_origin],
                   allow_methods=['GET', 'POST'], allow_headers=['Authorization', 'Content-Type'])
Actor = Annotated[UUID, Depends(actor)]
logger = logging.getLogger('tradetrace')


@app.middleware('http')
async def bounded_body(request: Request, call_next):
    # Stream and cap even when Content-Length is absent or dishonest.
    if request.method == 'POST':
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 4096:
                return JSONResponse({'detail': 'Request too large'}, status_code=413)
        request._body = bytes(body)
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.exception_handler(psycopg.Error)
async def database_error(request: Request, exc: psycopg.Error):
    # Never log SQL, parameters, URLs, credentials, or the exception message.
    logger.warning('database_request_failed type=%s sqlstate=%s', type(exc).__name__, exc.sqlstate or 'unavailable')
    code = {'42501': 403, '22023': 409, 'P0002': 404}.get(exc.sqlstate, 503)
    messages = {403: 'Permission denied', 409: 'Request conflicts with current state or idempotency key',
                404: 'Resource not found', 503: 'Request unavailable; retry with the same request ID'}
    if code == 503 and request.method == 'GET':
        messages[503] = 'Database temporarily unavailable. Your sign-in is valid; please refresh to try again.'
    return JSONResponse({'detail': messages[code]}, status_code=code)


@contextmanager
def connection(user: UUID):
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


class Funding(Mutation):
    amount_paise: int = Field(strict=True, gt=0, le=10_000_000_000)


@app.get('/health')
def health():
    return {'status': 'ok'}


@app.get('/trades')
def trades(user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)):
    with connection(user) as conn:
        result = conn.execute('SELECT * FROM private.trade_view ORDER BY deadline,id LIMIT %s OFFSET %s', (limit, offset)).fetchall()
    return result


@app.get('/dashboard')
def dashboard(user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)):
    # A single connection per dashboard load, instead of three parallel TLS
    # connections. Capabilities come from scoped database views, not email names.
    with connection(user) as conn:
        capabilities = conn.execute('''SELECT
            EXISTS(SELECT 1 FROM private.trade_view WHERE can_settle) AS can_settle,
            EXISTS(SELECT 1 FROM private.account_view WHERE can_fund) AS can_fund,
            (EXISTS(SELECT 1 FROM private.trade_view) OR EXISTS(SELECT 1 FROM private.account_view)) AS can_read''').fetchone()
        trades = conn.execute('SELECT * FROM private.trade_view ORDER BY deadline,id LIMIT %s OFFSET %s', (limit, offset)).fetchall()
        accounts = conn.execute('SELECT * FROM private.account_view ORDER BY id LIMIT %s OFFSET %s', (limit, offset)).fetchall()
        balances = conn.execute('SELECT *,balance=journal_balance AS matches FROM private.reconciliation_view ORDER BY account_id,asset LIMIT %s OFFSET %s', (limit, offset)).fetchall()
        batches = conn.execute('SELECT * FROM private.batch_view ORDER BY created_at DESC,id LIMIT %s OFFSET %s', (limit, offset)).fetchall()
    return {'actor_id': str(user), 'capabilities': capabilities, 'trades': trades,
            'accounts': accounts, 'report': {'balances': balances, 'batches': batches}}


@app.get('/accounts')
def accounts(user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)):
    with connection(user) as conn:
        result = conn.execute('SELECT * FROM private.account_view ORDER BY id LIMIT %s OFFSET %s', (limit, offset)).fetchall()
    return result


@app.get('/trades/{trade_id}/timeline')
def timeline(trade_id: UUID, user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)):
    with connection(user) as conn:
        conn.execute("SELECT private.require_permission('read',%s)", (trade_id,))
        attempts = conn.execute('SELECT * FROM private.timeline_view WHERE trade_id=%s ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s', (trade_id, limit, offset)).fetchall()
        scores = conn.execute('SELECT * FROM private.score_view WHERE trade_id=%s ORDER BY scored_at DESC,id DESC LIMIT %s OFFSET %s', (trade_id, limit, offset)).fetchall()
    return {'attempts': attempts, 'scores': scores}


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
        return conn.execute('SELECT private.top_up(%s,%s,%s) AS result', (account_id, body.amount_paise, body.request_id)).fetchone()['result']
    return run_transaction(lambda: connection(user), post)


@app.get('/reconciliation')
def reconciliation(user: Actor, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)):
    with connection(user) as conn:
        balances = conn.execute('SELECT *,balance=journal_balance AS matches FROM private.reconciliation_view ORDER BY account_id,asset LIMIT %s OFFSET %s', (limit, offset)).fetchall()
        batches = conn.execute('SELECT * FROM private.batch_view ORDER BY created_at DESC,id LIMIT %s OFFSET %s', (limit, offset)).fetchall()
    return {'balances': balances, 'batches': batches}
