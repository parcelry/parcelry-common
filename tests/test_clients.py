import json

import httpx
import pytest

from parcelry_common import clients
from parcelry_common.auth import verify_service_token
from parcelry_common.clients import CoreClient, InventoryClient, ServiceClient, ShippingClient
from parcelry_common.errors import InsufficientStock, ServiceError, ServiceUnavailable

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
    client = ServiceClient("http://inventory:8080/", "core-api", "inventory", SECRET, transport=rec.transport)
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
    client = ServiceClient("http://core-api:8000", "shipping", "core-api", SECRET, transport=rec.transport)
    with pytest.raises(ServiceError) as excinfo:
        client.get("/internal/orders/o1")
    err = excinfo.value
    assert (err.status, err.code, err.message, err.details) == (404, "not_found", "order not found", None)
    assert not err.retryable


def test_non_json_error_body():
    rec = Recorder(httpx.Response(400, text="<html>bad</html>"))
    client = ServiceClient("http://core-api:8000", "shipping", "core-api", SECRET, transport=rec.transport)
    with pytest.raises(ServiceError) as excinfo:
        client.post("/internal/things", json={})
    assert (excinfo.value.status, excinfo.value.code) == (400, "http_400")


def test_get_retries_then_succeeds():
    rec = Recorder(httpx.Response(503), httpx.ConnectError("refused"), ok({"ok": True}))
    client = ServiceClient("http://core-api:8000", "shipping", "core-api", SECRET, transport=rec.transport)
    assert client.get("/internal/orders/o1") == {"ok": True}
    assert len(rec.requests) == 3


def test_get_gives_up_after_three_attempts():
    rec = Recorder(httpx.Response(503), httpx.Response(503), httpx.Response(503))
    client = ServiceClient("http://core-api:8000", "shipping", "core-api", SECRET, transport=rec.transport)
    with pytest.raises(ServiceError) as excinfo:
        client.get("/internal/orders/o1")
    assert excinfo.value.status == 503
    assert excinfo.value.retryable


def test_unreachable_raises_service_unavailable():
    boom = httpx.ConnectTimeout("timed out")
    rec = Recorder(boom, boom, boom)
    client = ServiceClient("http://core-api:8000", "shipping", "core-api", SECRET, transport=rec.transport)
    with pytest.raises(ServiceUnavailable) as excinfo:
        client.get("/internal/orders/o1")
    assert excinfo.value.status == 0
    assert excinfo.value.retryable
    assert isinstance(excinfo.value, ServiceError)


def test_post_is_not_retried():
    rec = Recorder(httpx.Response(503), ok({}))
    client = ServiceClient("http://core-api:8000", "shipping", "core-api", SECRET, transport=rec.transport)
    with pytest.raises(ServiceError):
        client.post("/internal/things", json={"a": 1})
    assert len(rec.requests) == 1


def inventory(*responses):
    rec = Recorder(*responses)
    return InventoryClient("http://inventory:8080", "core-api", SECRET, transport=rec.transport), rec


def test_reserve():
    reservation = {"reservation_id": "r1", "order_id": "o1", "warehouse_code": "AMS1", "status": "active"}
    client, rec = inventory(ok(reservation, status=201))
    lines = [{"sku": "TEE-M", "quantity": 2}]
    assert client.reserve("o1", "c1", lines, preferred_warehouse="AMS1") == reservation
    request = rec.requests[0]
    assert (request.method, request.url.path) == ("POST", "/internal/reservations")
    assert json.loads(request.content) == {
        "order_id": "o1", "customer_id": "c1", "lines": lines, "preferred_warehouse": "AMS1",
    }
    token = request.headers["Authorization"].split(" ")[1]
    assert verify_service_token(token, SECRET, "inventory")["iss"] == "core-api"


def test_reserve_existing_reservation_returns_200_body():
    client, rec = inventory(ok({"reservation_id": "r1"}))
    assert client.reserve("o1", "c1", [{"sku": "TEE-M", "quantity": 2}]) == {"reservation_id": "r1"}
    assert "preferred_warehouse" not in json.loads(rec.requests[0].content)


def test_reserve_insufficient_stock():
    details = [{"sku": "TEE-M", "requested": 2, "available": 1}]
    client, _ = inventory(error(409, "insufficient_stock", "not enough stock", details=details))
    with pytest.raises(InsufficientStock) as excinfo:
        client.reserve("o1", "c1", [{"sku": "TEE-M", "quantity": 2}])
    assert excinfo.value.details == details
    assert excinfo.value.status == 409
    assert excinfo.value.code == "insufficient_stock"
    assert isinstance(excinfo.value, ServiceError)


def test_reserve_other_conflict_is_a_plain_service_error():
    client, _ = inventory(error(409, "conflict"))
    with pytest.raises(ServiceError) as excinfo:
        client.reserve("o1", "c1", [])
    assert not isinstance(excinfo.value, InsufficientStock)


def test_release():
    client, rec = inventory(httpx.Response(204))
    assert client.release("r1") is None
    assert (rec.requests[0].method, rec.requests[0].url.path) == ("DELETE", "/internal/reservations/r1")


def test_release_committed_reservation():
    client, _ = inventory(error(409, "already_committed"))
    with pytest.raises(ServiceError) as excinfo:
        client.release("r1")
    assert excinfo.value.status == 409


def test_availability_fills_in_unknown_skus():
    client, rec = inventory(ok({"items": [{"sku": "TEE-M", "available": 4}]}))
    assert client.availability("c1", ["TEE-M", "MUG"]) == {"TEE-M": 4, "MUG": 0}
    assert dict(rec.requests[0].url.params) == {"customer_id": "c1", "sku": "TEE-M,MUG"}
    assert rec.requests[0].url.path == "/internal/availability"


def test_get_skus():
    item = {"sku": "TEE-M", "name": "Tee", "weight_grams": 180, "length_mm": 1, "width_mm": 2, "height_mm": 3}
    client, rec = inventory(ok({"items": [item]}))
    assert client.get_skus("c1", ["TEE-M"]) == [item]
    assert rec.requests[0].url.path == "/internal/skus"
    assert dict(rec.requests[0].url.params) == {"customer_id": "c1", "sku": "TEE-M"}


def test_empty_sku_list_makes_no_call():
    client, rec = inventory()
    assert client.availability("c1", []) == {}
    assert client.get_skus("c1", []) == []
    assert rec.requests == []


def test_shipping_client():
    rate = {"carrier": "velo", "service": "express", "amount_cents": 990, "currency": "EUR", "estimated_days": 1}
    rec = Recorder(ok({"items": [{"id": "s1", "orderId": "o1"}]}), ok(rate))
    client = ShippingClient("http://shipping-api:3000", "core-api", SECRET, transport=rec.transport)
    assert client.list_shipments("o1") == [{"id": "s1", "orderId": "o1"}]
    ship_to = {"city": "Utrecht", "country": "NL", "postal_code": "3511"}
    assert client.quote_rate("c1", ship_to, "express", 540) == rate

    listing, quote = rec.requests
    assert listing.url.path == "/internal/shipments"
    assert dict(listing.url.params) == {"order_id": "o1"}
    assert (quote.method, quote.url.path) == ("POST", "/internal/rates/quote")
    assert json.loads(quote.content) == {
        "customer_id": "c1", "ship_to": ship_to, "service_level": "express", "weight_grams": 540,
    }
    token = quote.headers["Authorization"].split(" ")[1]
    assert verify_service_token(token, SECRET, "shipping")["iss"] == "core-api"


def test_core_client():
    rec = Recorder(ok({"id": "o1"}), ok({"id": "c1"}))
    client = CoreClient("http://core-api:8000", "shipping", SECRET, transport=rec.transport)
    assert client.get_order("o1") == {"id": "o1"}
    assert client.get_customer("c1") == {"id": "c1"}
    assert [r.url.path for r in rec.requests] == ["/internal/orders/o1", "/internal/customers/c1"]
    token = rec.requests[0].headers["Authorization"].split(" ")[1]
    assert verify_service_token(token, SECRET, "core-api")["iss"] == "shipping"


def test_old_client_name_is_kept():
    assert clients.InternalServiceClient is ServiceClient
