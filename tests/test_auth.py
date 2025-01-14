import time

import jwt
import pytest

from parcelry_common import auth
from parcelry_common.errors import AuthError

SECRET = "unit-test-service-secret-0123456789abcdef"


def test_service_token_round_trip():
    token = auth.mint_service_token(SECRET, "core-api", "inventory")
    claims = auth.verify_service_token(token, SECRET, "inventory")
    assert claims["iss"] == "core-api"
    assert claims["aud"] == "inventory"
    assert claims["scope"] == "internal"
    assert claims["exp"] - claims["iat"] == 120


def test_service_token_wrong_audience():
    token = auth.mint_service_token(SECRET, "core-api", "inventory")
    with pytest.raises(AuthError):
        auth.verify_service_token(token, SECRET, "shipping")


def test_service_token_wrong_secret():
    token = auth.mint_service_token(SECRET, "core-api", "inventory")
    with pytest.raises(AuthError):
        auth.verify_service_token(token, SECRET + "x", "inventory")


def test_service_token_expired():
    now = int(time.time())
    claims = {"iss": "core-api", "aud": "inventory", "iat": now - 600, "exp": now - 300, "scope": "internal"}
    token = jwt.encode(claims, SECRET, algorithm="HS256")
    with pytest.raises(AuthError):
        auth.verify_service_token(token, SECRET, "inventory")


def test_service_token_requires_internal_scope():
    now = int(time.time())
    claims = {"iss": "core-api", "aud": "inventory", "iat": now, "exp": now + 60}
    token = jwt.encode(claims, SECRET, algorithm="HS256")
    with pytest.raises(AuthError):
        auth.verify_service_token(token, SECRET, "inventory")


def test_service_token_rejects_other_algorithms():
    now = int(time.time())
    claims = {"iss": "core-api", "aud": "inventory", "iat": now, "exp": now + 60, "scope": "internal"}
    token = jwt.encode(claims, SECRET, algorithm="HS512")
    with pytest.raises(AuthError):
        auth.verify_service_token(token, SECRET, "inventory")


@pytest.mark.parametrize("ttl", [0, -5, 301])
def test_service_token_ttl_bounds(ttl):
    with pytest.raises(ValueError):
        auth.mint_service_token(SECRET, "core-api", "inventory", ttl=ttl)


def test_missing_secret():
    with pytest.raises(AuthError):
        auth.mint_service_token("", "core-api", "inventory")
    with pytest.raises(AuthError):
        auth.verify_service_token("x.y.z", "", "inventory")


def test_garbage_token():
    with pytest.raises(AuthError):
        auth.verify_service_token("not-a-token", SECRET, "inventory")
