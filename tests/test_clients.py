import httpx
import pytest

from parcelry_common import clients
from parcelry_common.auth import verify_service_token
from parcelry_common.clients import InternalServiceClient
from parcelry_common.errors import ServiceError, ServiceUnavailable

SECRET = "unit-test-service-secret-0123456789abcdef"


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(clients.time, "sleep", lambda seconds: None)


class Recorder:
    """httpx transport that replays queued responses and records requests."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.transport = httpx.MockTransport(self._handle)

    def _handle(self, request):
        self.requests.append(request)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def ok(body, status=200):
    return httpx.Response(status, json=body)


def error(status, code, message="nope", **extra):
    return httpx.Response(status, json={"error": dict(code=code, message=message, **extra)})


def test_request_carries_fresh_service_token():
    rec = Recorder(ok({"a": 1}), ok({"a": 2}))
    client = InternalServiceClient("http://inventory:8080/", "core-api", "inventory", SECRET, transport=rec.transport)
    assert client.get("/internal/skus", params={"customer_id": "c1"}) == {"a": 1}
    client.get("/internal/skus")

    first = rec.requests[0]
    assert str(first.url) == "http://inventory:8080/internal/skus?customer_id=c1"
    scheme, token = first.headers["Authorization"].split(" ")
    assert scheme == "Bearer"
    claims = verify_service_token(token, SECRET, "inventory")
    assert claims["iss"] == "core-api"
    assert "X-Internal-Token" not in first.headers


def test_error_body_is_parsed():
    rec = Recorder(error(404, "not_found", "order not found"))
    client = InternalServiceClient("http://core-api:8000", "shipping", "core-api", SECRET, transport=rec.transport)
    with pytest.raises(ServiceError) as excinfo:
        client.get("/internal/orders/o1")
    err = excinfo.value
    assert (err.status, err.code, err.message, err.details) == (404, "not_found", "order not found", None)
    assert not err.retryable


def test_non_json_error_body():
    rec = Recorder(httpx.Response(400, text="<html>bad</html>"))
    client = InternalServiceClient("http://core-api:8000", "shipping", "core-api", SECRET, transport=rec.transport)
    with pytest.raises(ServiceError) as excinfo:
        client.post("/internal/things", json={})
    assert (excinfo.value.status, excinfo.value.code) == (400, "http_400")


def test_get_retries_then_succeeds():
    rec = Recorder(httpx.Response(503), httpx.ConnectError("refused"), ok({"ok": True}))
    client = InternalServiceClient("http://core-api:8000", "shipping", "core-api", SECRET, transport=rec.transport)
    assert client.get("/internal/orders/o1") == {"ok": True}
    assert len(rec.requests) == 3


def test_get_gives_up_after_three_attempts():
    rec = Recorder(httpx.Response(503), httpx.Response(503), httpx.Response(503))
    client = InternalServiceClient("http://core-api:8000", "shipping", "core-api", SECRET, transport=rec.transport)
    with pytest.raises(ServiceError) as excinfo:
        client.get("/internal/orders/o1")
    assert excinfo.value.status == 503
    assert excinfo.value.retryable


def test_unreachable_raises_service_unavailable():
    boom = httpx.ConnectTimeout("timed out")
    rec = Recorder(boom, boom, boom)
    client = InternalServiceClient("http://core-api:8000", "shipping", "core-api", SECRET, transport=rec.transport)
    with pytest.raises(ServiceUnavailable) as excinfo:
        client.get("/internal/orders/o1")
    assert excinfo.value.status == 0
    assert excinfo.value.retryable
    assert isinstance(excinfo.value, ServiceError)


def test_post_is_not_retried():
    rec = Recorder(httpx.Response(503), ok({}))
    client = InternalServiceClient("http://core-api:8000", "shipping", "core-api", SECRET, transport=rec.transport)
    with pytest.raises(ServiceError):
        client.post("/internal/things", json={"a": 1})
    assert len(rec.requests) == 1
