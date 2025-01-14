"""Minting and verifying service tokens for ``/internal/*`` calls.

Tokens are HS256 JWTs signed with ``SERVICE_AUTH_SECRET``.
"""
from __future__ import annotations

import time
from typing import Any, Dict

import jwt

from parcelry_common.errors import AuthError

ALGORITHM = "HS256"
SERVICE_SCOPE = "internal"
MAX_SERVICE_TTL = 300


def mint_service_token(secret: str, issuer: str, audience: str, ttl: int = 120) -> str:
    """Return a token that lets service ``issuer`` call ``audience``."""
    if not secret:
        raise AuthError("service auth secret is not configured")
    if ttl <= 0 or ttl > MAX_SERVICE_TTL:
        raise ValueError(f"ttl must be between 1 and {MAX_SERVICE_TTL} seconds")
    now = int(time.time())
    claims = {"iss": issuer, "aud": audience, "iat": now, "exp": now + ttl, "scope": SERVICE_SCOPE}
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def verify_service_token(token: str, secret: str, audience: str) -> Dict[str, Any]:
    """Check a service token addressed to ``audience`` and return its claims."""
    if not secret:
        raise AuthError("service auth secret is not configured")
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            audience=audience,
            options={"require": ["exp", "aud", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthError(f"invalid service token: {exc}") from exc
    if claims.get("scope") != SERVICE_SCOPE:
        raise AuthError("invalid service token: scope is not 'internal'")
    return claims
