import pytest
import requests

from parcelry_common.http import InternalClient, ServiceError

from .fakes import FakeResponse, FakeSession


def client(*responses):
    session = FakeSession(*responses)
    return InternalClient("http://core-api:8000/", "s3cret", session=session), session


def test_get_sends_internal_token():
    c, session = client(FakeResponse(200, {"id": "c1"}))
    assert c.get("/internal/customers/c1", params={"x": "1"}) == {"id": "c1"}
    method, url, kwargs = session.requests[0]
    assert (method, url) == ("GET", "http://core-api:8000/internal/customers/c1")
    assert kwargs["headers"]["X-Internal-Token"] == "s3cret"
    assert kwargs["params"] == {"x": "1"}
    assert kwargs["timeout"] == 5


def test_no_content_returns_none():
    c, _ = client(FakeResponse(204))
    assert c.delete("/internal/things/1") is None


def test_error_body_is_parsed():
    body = {"error": {"code": "not_found", "message": "customer not found"}}
    c, _ = client(FakeResponse(404, body, reason="Not Found"))
    with pytest.raises(ServiceError) as excinfo:
        c.get("/internal/customers/nope")
    err = excinfo.value
    assert (err.status, err.code, err.message) == (404, "not_found", "customer not found")
    assert not err.retryable


def test_non_json_error_body():
    c, _ = client(FakeResponse(400, text="<html>bad</html>", reason="Bad Request"))
    with pytest.raises(ServiceError) as excinfo:
        c.post("/internal/things", json={})
    assert excinfo.value.code == "http_400"
    assert excinfo.value.message == "Bad Request"


def test_unreachable_raises_service_error_with_status_zero():
    boom = requests.ConnectionError("refused")
    c, _ = client(boom)
    with pytest.raises(ServiceError) as excinfo:
        c.get("/internal/orders/o1")
    assert (excinfo.value.status, excinfo.value.code) == (0, "unreachable")
