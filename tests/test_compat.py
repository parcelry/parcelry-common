import httpx
import pytest

from parcelry_common.compat import InternalClient, ServiceError


def test_internal_client_warns_and_sends_static_token():
    seen = []

    def handle(request):
        seen.append(request)
        return httpx.Response(200, json={"id": "c1"})

    with pytest.warns(DeprecationWarning):
        client = InternalClient("http://core-api:8000/", "s3cret", transport=httpx.MockTransport(handle))
    assert client.get("/internal/customers/c1") == {"id": "c1"}
    assert seen[0].headers["X-Internal-Token"] == "s3cret"
    assert "Authorization" not in seen[0].headers


def test_internal_client_raises_service_error():
    def handle(request):
        return httpx.Response(403, json={"error": {"code": "forbidden", "message": "bad token"}})

    with pytest.warns(DeprecationWarning):
        client = InternalClient("http://core-api:8000", "wrong", transport=httpx.MockTransport(handle))
    with pytest.raises(ServiceError) as excinfo:
        client.get("/internal/customers/c1")
    assert (excinfo.value.status, excinfo.value.code) == (403, "forbidden")
