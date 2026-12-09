import json
import logging
from functools import lru_cache
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings

bearer = HTTPBearer(auto_error=False)
CLOCK_SKEW_SECONDS = 30


@lru_cache
def key_client():
    return jwt.PyJWKClient(settings().supabase_url.rstrip('/') + '/auth/v1/.well-known/jwks.json', timeout=5)


def actor(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> UUID:
    if not credentials:
        raise HTTPException(401, 'Sign in required', headers={'WWW-Authenticate': 'Bearer'})
    try:
        token = credentials.credentials
        if len(token) > 8192:
            raise ValueError('Oversized token')
        key = key_client().get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=['ES256', 'RS256'],
            issuer=settings().supabase_url.rstrip('/') + '/auth/v1',
            audience='authenticated',
            leeway=CLOCK_SKEW_SECONDS,
            options={'require': ['sub', 'exp', 'iat', 'iss', 'aud']},
        )
        if claims.get('role') != 'authenticated' or claims.get('is_anonymous', False):
            raise ValueError('Unsupported identity')
        return UUID(claims['sub'])
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        # Only the exception type: never log bearer tokens, claims, or key material.
        logging.getLogger('tradetrace').warning(
            json.dumps({'event': 'authentication_rejected', 'type': type(exc).__name__})
        )
        raise HTTPException(401, 'Invalid or expired access token', headers={'WWW-Authenticate': 'Bearer'}) from None
