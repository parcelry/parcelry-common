import pytest
import requests

from parcelry_common import http
from parcelry_common.http import CoreClient, InternalClient, ServiceError

from .fakes import FakeResponse, FakeSession


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(http.time, "sleep", lambda seconds: None)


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


def test_get_retries_on_503_then_succeeds():
    c, session = client(FakeResponse(503), FakeResponse(502), FakeResponse(200, {"ok": True}))
    assert c.get("/internal/orders/o1") == {"ok": True}
    assert len(session.requests) == 3


def test_get_gives_up_after_three_attempts():
    c, session = client(FakeResponse(503), FakeResponse(503), FakeResponse(503, reason="Unavailable"))
    with pytest.raises(ServiceError) as excinfo:
        c.get("/internal/orders/o1")
    assert excinfo.value.status == 503
    assert excinfo.value.retryable
    assert len(session.requests) == 3


def test_get_retries_connection_errors():
    boom = requests.ConnectionError("refused")
    c, session = client(boom, FakeResponse(200, {"ok": True}))
    assert c.get("/internal/orders/o1") == {"ok": True}
    assert len(session.requests) == 2


def test_unreachable_raises_service_error_with_status_zero():
    boom = requests.ConnectionError("refused")
    c, _ = client(boom, boom, boom)
    with pytest.raises(ServiceError) as excinfo:
        c.get("/internal/orders/o1")
    assert (excinfo.value.status, excinfo.value.code) == (0, "unreachable")


def test_post_is_not_retried():
    c, session = client(FakeResponse(503), FakeResponse(200, {}))
    with pytest.raises(ServiceError):
        c.post("/internal/things", json={"a": 1})
    assert len(session.requests) == 1


def test_core_client_paths():
    session = FakeSession(FakeResponse(200, {"id": "c1"}), FakeResponse(200, {"id": "o1"}))
    core = CoreClient("http://core-api:8000", "s3cret", session=session)
    assert core.get_customer("c1") == {"id": "c1"}
    assert core.get_order("o1") == {"id": "o1"}
    assert [r[1] for r in session.requests] == [
        "http://core-api:8000/internal/customers/c1",
        "http://core-api:8000/internal/orders/o1",
    ]
