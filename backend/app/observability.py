"""Allowlisted JSON events; never serialize request bodies, headers or exceptions."""

import json
import logging
from time import perf_counter
from uuid import uuid4

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

logger = logging.getLogger('tradetrace')


def error_response(request, status, detail, code, headers=None):
    return JSONResponse(
        {'detail': detail, 'error': {'code': code, 'request_id': getattr(request.state, 'request_id', None)}},
        status_code=status,
        headers=headers,
    )


def install(app):
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter('%(message)s'))
        logger.addHandler(handler)

    @app.middleware('http')
    async def request_log(request: Request, call_next):
        request.state.request_id = str(uuid4())
        start = perf_counter()
        response = await call_next(request)
        response.headers['X-Request-ID'] = request.state.request_id
        route = request.scope.get('route')
        logger.info(
            json.dumps(
                {
                    'event': 'http_request',
                    'request_id': request.state.request_id,
                    'method': request.method,
                    'route': getattr(route, 'path', 'unmatched'),
                    'status': response.status_code,
                    'duration_ms': round((perf_counter() - start) * 1000, 2),
                }
            )
        )
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error_response(request, exc.status_code, exc.detail, f'http_{exc.status_code}', exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        # Validation errors can embed input values; do not echo those fields.
        return error_response(request, 422, 'Invalid request input', 'invalid_input')
