import time

import jwt
import pytest

from parcelry_common import auth
from parcelry_common.errors import AuthError

SECRET = "unit-test-service-secret-0123456789abcdef"
USER_SECRET = "unit-test-user-secret-0123456789abcdef!!"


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


def test_user_token_is_not_a_service_token():
    token = auth.mint_user_token(SECRET, "u1", "ops@parcelry.example", "staff")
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
    with pytest.raises(AuthError):
        auth.verify_user_token("not-a-token", USER_SECRET)


def test_user_token_round_trip():
    token = auth.mint_user_token(USER_SECRET, "u1", "buyer@merchant.example", "merchant_admin", customer_id="c1")
    claims = auth.verify_user_token(token, USER_SECRET)
    assert claims.sub == claims.user_id == "u1"
    assert claims.email == "buyer@merchant.example"
    assert claims.role == "merchant_admin"
    assert claims.customer_id == "c1"
    assert claims.exp - claims.iat == 8 * 3600
    assert not claims.is_staff
    assert claims.can_access_customer("c1")
    assert not claims.can_access_customer("c2")
    assert jwt.decode(token, USER_SECRET, algorithms=["HS256"])["iss"] == "parcelry-core"


def test_staff_has_no_customer_and_sees_all():
    token = auth.mint_user_token(USER_SECRET, "u2", "ops@parcelry.example", "staff")
    claims = auth.verify_user_token(token, USER_SECRET)
    assert claims.customer_id is None
    assert claims.is_staff
    assert claims.can_access_customer("anything")


def test_user_token_wrong_issuer():
    now = int(time.time())
    claims = {"sub": "u1", "email": "a@b.example", "role": "staff", "customer_id": None,
              "iat": now, "exp": now + 60, "iss": "someone-else"}
    token = jwt.encode(claims, USER_SECRET, algorithm="HS256")
    with pytest.raises(AuthError):
        auth.verify_user_token(token, USER_SECRET)


def test_user_token_expired():
    token = auth.mint_user_token(USER_SECRET, "u1", "a@b.example", "staff", ttl=-60)
    with pytest.raises(AuthError):
        auth.verify_user_token(token, USER_SECRET)


def test_user_token_unknown_role():
    now = int(time.time())
    claims = {"sub": "u1", "email": "a@b.example", "role": "root", "iat": now, "exp": now + 60,
              "iss": "parcelry-core"}
    token = jwt.encode(claims, USER_SECRET, algorithm="HS256")
    with pytest.raises(AuthError):
        auth.verify_user_token(token, USER_SECRET)
    with pytest.raises(ValueError):
        auth.mint_user_token(USER_SECRET, "u1", "a@b.example", "root")
