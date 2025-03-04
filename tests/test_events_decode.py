import json

import pytest

from parcelry_common.events import DecodeError, decode

V1 = {"event": "order.confirmed", "timestamp": 1764583200.0, "payload": {"order_id": "o1"}}
V2 = {
    "id": "0b0e7c1e-58a5-4f0f-9d0a-3a8a1d6f6f10",
    "type": "shipment.shipped",
    "version": 2,
    "occurred_at": "2026-12-01T10:00:00Z",
    "source": "shipping",
    "correlation_id": None,
    "data": {"shipment_id": "s1"},
}


def test_decode_v1():
    body = json.dumps(V1).encode()
    event = decode(body)
    assert event.type == "order.confirmed"
    assert event.data == {"order_id": "o1"}
    assert event.occurred_at == "2025-12-01T10:00:00Z"
    assert event.raw == V1


def test_v1_id_is_derived_from_body_and_stable():
    body = json.dumps(V1).encode()
    first, second = decode(body), decode(body)
    assert first.id == second.id
    assert len(first.id) == 40
    other = decode(json.dumps(dict(V1, payload={"order_id": "o2"})).encode())
    assert other.id != first.id


def test_decode_v2():
    event = decode(json.dumps(V2).encode())
    assert event.id == V2["id"]
    assert event.type == "shipment.shipped"
    assert event.data == {"shipment_id": "s1"}
    assert event.occurred_at == "2026-12-01T10:00:00Z"


def test_v2_keys_win_when_both_present():
    both = dict(V2, event="legacy.name", timestamp=1.0, payload={"old": True})
    event = decode(json.dumps(both).encode())
    assert event.type == "shipment.shipped"
    assert event.data == {"shipment_id": "s1"}
    assert event.occurred_at == "2026-12-01T10:00:00Z"


def test_missing_data_becomes_empty_dict():
    assert decode(b'{"type": "stock.low", "id": "abc"}').data == {}
    assert decode(b'{"type": "stock.low", "id": "abc"}').occurred_at is None


def test_accepts_str():
    assert decode(json.dumps(V2)).id == V2["id"]


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]", b"{}", b'{"type": 5}', b"\xff\xfe"])
def test_rejects_garbage(body):
    with pytest.raises(DecodeError):
        decode(body)
