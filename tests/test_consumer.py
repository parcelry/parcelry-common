import json

from parcelry_common.events import Consumer

from .fakes import FakeChannel, FakeConnection, FakeMethod, FakeProperties

V1 = {"event": "order.confirmed", "timestamp": 1764583200.0, "payload": {"order_id": "o1"}}
BODY = json.dumps(V1).encode()


def make(handler, **kwargs):
    consumer = Consumer("amqp://unused", "mailer.events", ["order.*", "shipment.shipped"], handler, **kwargs)
    consumer._connection = FakeConnection()
    return consumer


def test_acks_after_handler_returns():
    seen = []
    channel = FakeChannel()
    make(seen.append)._on_message(channel, FakeMethod(7), FakeProperties(), BODY)
    assert [e.type for e in seen] == ["order.confirmed"]
    assert channel.calls == [("basic_ack", (7,), {})]
