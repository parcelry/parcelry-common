import datetime
import json
import uuid

import pytest

from parcelry_common import events
from parcelry_common.errors import DecodeError
from parcelry_common.events import Envelope, parse_time


def test_new_fills_in_id_time_and_version():
    envelope = Envelope.new("order.confirmed", {"order_id": "o1"}, source="core-api")
    assert uuid.UUID(envelope.id).version == 4
    assert envelope.version == 2
    assert envelope.source == "core-api"
    assert envelope.correlation_id is None
    moment = parse_time(envelope.occurred_at)
    assert abs((datetime.datetime.now(datetime.timezone.utc) - moment).total_seconds()) < 5
    assert envelope.occurred_at.endswith("Z")


def test_to_json_has_v2_and_legacy_keys():
    envelope = Envelope(
        id="0b0e7c1e-58a5-4f0f-9d0a-3a8a1d6f6f10",
        type="order.confirmed",
        data={"order_id": "o1"},
        occurred_at="2026-12-01T10:00:00.250Z",
        source="core-api",
        correlation_id="req-1",
    )
    assert json.loads(envelope.to_json()) == {
        "id": "0b0e7c1e-58a5-4f0f-9d0a-3a8a1d6f6f10",
        "type": "order.confirmed",
        "version": 2,
        "occurred_at": "2026-12-01T10:00:00.250Z",
        "source": "core-api",
        "correlation_id": "req-1",
        "data": {"order_id": "o1"},
        "event": "order.confirmed",
        "timestamp": 1796119200.25,
        "payload": {"order_id": "o1"},
    }


def test_round_trip():
    envelope = Envelope.new("stock.low", {"sku": "TEE-M"}, source="inventory", correlation_id="abc")
    assert Envelope.from_json(envelope.to_json()) == envelope


def test_from_json_v2_only_message():
    body = json.dumps({
        "id": "e1", "type": "shipment.shipped", "version": 2, "occurred_at": "2026-12-01T10:00:00Z",
        "source": "shipping", "correlation_id": None, "data": {"shipment_id": "s1"}, "extra": "ignored",
    }).encode()
    envelope = Envelope.from_json(body)
    assert (envelope.id, envelope.type, envelope.source) == ("e1", "shipment.shipped", "shipping")
    assert envelope.data == {"shipment_id": "s1"}
    assert envelope.occurred_at == "2026-12-01T10:00:00Z"
    assert envelope.raw["extra"] == "ignored"


def test_from_json_v1_message():
    body = json.dumps({"event": "order.created", "timestamp": 1796119200.0, "payload": {"order_id": "o1"}})
    envelope = Envelope.from_json(body)
    again = Envelope.from_json(body.encode())
    assert envelope.type == "order.created"
    assert envelope.data == {"order_id": "o1"}
    assert envelope.occurred_at == "2026-12-01T10:00:00.000Z"
    assert envelope.version == 1
    assert envelope.source is None
    assert envelope.id == again.id
    assert uuid.UUID(envelope.id)


def test_v2_keys_win_when_both_present():
    body = json.dumps({
        "id": "e1", "type": "new.name", "occurred_at": "2026-12-01T10:00:00Z", "data": {"n": 2},
        "event": "old.name", "timestamp": 1.0, "payload": {"n": 1},
    })
    envelope = Envelope.from_json(body)
    assert (envelope.type, envelope.data, envelope.occurred_at) == ("new.name", {"n": 2}, "2026-12-01T10:00:00Z")


@pytest.mark.parametrize("body", [b"not json", b"[1]", b"{}", b'{"type": 5}', b"\xff",
                                  b'{"event": "x", "timestamp": "soon"}'])
def test_rejects_garbage(body):
    with pytest.raises(DecodeError):
        Envelope.from_json(body)
    with pytest.raises(ValueError):
        Envelope.from_json(body)


@pytest.mark.parametrize("text,expected", [
    ("2026-12-01T10:00:00Z", datetime.datetime(2026, 12, 1, 10, 0, 0, 0, datetime.timezone.utc)),
    ("2026-12-01T10:00:00.5Z", datetime.datetime(2026, 12, 1, 10, 0, 0, 500000, datetime.timezone.utc)),
    ("2026-12-01T10:00:00.123456789Z", datetime.datetime(2026, 12, 1, 10, 0, 0, 123456, datetime.timezone.utc)),
    ("2026-12-01T11:00:00+01:00", datetime.datetime(2026, 12, 1, 10, 0, 0, 0, datetime.timezone.utc)),
    ("2026-12-01T10:00:00", datetime.datetime(2026, 12, 1, 10, 0, 0, 0, datetime.timezone.utc)),
])
def test_parse_time(text, expected):
    assert parse_time(text) == expected


def test_parse_time_rejects_garbage():
    with pytest.raises(ValueError):
        parse_time("yesterday")


def test_decode_alias_warns():
    body = Envelope.new("stock.low", {}, source="inventory").to_json()
    with pytest.warns(DeprecationWarning):
        assert events.decode(body).type == "stock.low"
