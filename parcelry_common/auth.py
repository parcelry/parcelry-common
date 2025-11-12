"""Minting and verifying the platform's HS256 tokens.

Two kinds of token exist:

* service tokens, sent on ``/internal/*`` calls between services and signed
  with ``SERVICE_AUTH_SECRET``;
* user tokens, issued by core-api at login and signed with ``JWT_SECRET``.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

import jwt

from parcelry_common.errors import AuthError

ALGORITHM = "HS256"
SERVICE_SCOPE = "internal"
MAX_SERVICE_TTL = 300
USER_ISSUER = "parcelry-core"
USER_TTL = 8 * 3600
ROLES = ("staff", "merchant_admin", "merchant_user")
# tolerated clock drift between pods, seconds
LEEWAY = 5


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
            leeway=LEEWAY,
            options={"require": ["exp", "aud", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthError(f"invalid service token: {exc}") from exc
    if claims.get("scope") != SERVICE_SCOPE:
        raise AuthError("invalid service token: scope is not 'internal'")
    return claims


@dataclass(frozen=True)
class UserClaims:
    sub: str
    email: str
    role: str
    customer_id: Optional[str]
    iat: int
    exp: int

    @property
    def user_id(self) -> str:
        return self.sub

    @property
    def is_staff(self) -> bool:
        return self.role == "staff"

    def can_access_customer(self, customer_id: Optional[str]) -> bool:
        """Staff see every tenant, merchants only their own."""
        return self.is_staff or (customer_id is not None and customer_id == self.customer_id)


def mint_user_token(
    secret: str,
    user_id: str,
    email: str,
    role: str,
    customer_id: Optional[str] = None,
    ttl: int = USER_TTL,
) -> str:
    if not secret:
        raise AuthError("JWT secret is not configured")
    if role not in ROLES:
        raise ValueError(f"unknown role {role!r}")
    now = int(time.time())
    claims = {
        "sub": str(user_id),
        "email": email,
        "customer_id": str(customer_id) if customer_id else None,
        "role": role,
        "iat": now,
        "exp": now + ttl,
        "iss": USER_ISSUER,
    }
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def verify_user_token(token: str, secret: str) -> UserClaims:
    if not secret:
        raise AuthError("JWT secret is not configured")
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            issuer=USER_ISSUER,
            leeway=LEEWAY,
            options={"require": ["exp", "iss", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthError(f"invalid token: {exc}") from exc
    role = claims.get("role")
    if role not in ROLES:
        raise AuthError(f"invalid token: unknown role {role!r}")
    return UserClaims(
        sub=claims["sub"],
        email=claims.get("email", ""),
        role=role,
        customer_id=claims.get("customer_id"),
        iat=int(claims.get("iat", 0)),
        exp=int(claims["exp"]),
    )
