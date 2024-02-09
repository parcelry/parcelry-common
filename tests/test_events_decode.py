import json

import pytest

from parcelry_common.events import DecodeError, decode

V1 = {"event": "order.confirmed", "timestamp": 1764583200.0, "payload": {"order_id": "o1"}}


def test_decode():
    body = json.dumps(V1).encode()
    event = decode(body)
    assert event.type == "order.confirmed"
    assert event.data == {"order_id": "o1"}
    assert event.occurred_at == "2025-12-01T10:00:00Z"
    assert event.raw == V1


def test_id_is_derived_from_body_and_stable():
    body = json.dumps(V1).encode()
    first, second = decode(body), decode(body)
    assert first.id == second.id
    assert len(first.id) == 40
    other = decode(json.dumps(dict(V1, payload={"order_id": "o2"})).encode())
    assert other.id != first.id


def test_missing_data_becomes_empty_dict():
    assert decode(b'{"event": "stock.low"}').data == {}
    assert decode(b'{"event": "stock.low"}').occurred_at is None


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]", b"{}", b'{"event": 5}', b"\xff\xfe"])
def test_rejects_garbage(body):
    with pytest.raises(DecodeError):
        decode(body)
