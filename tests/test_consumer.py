import json

from parcelry_common import events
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


def test_run_forever_reconnects_with_backoff(monkeypatch):
    consumer = make(lambda e: None)
    attempts = []
    waits = []

    def connect():
        attempts.append(1)
        if len(attempts) < 3:
            raise events.pika.exceptions.AMQPConnectionError("down")
        consumer._stopping.set()

    monkeypatch.setattr(consumer, "_connect", connect)
    monkeypatch.setattr(consumer._stopping, "wait", waits.append)
    consumer.run_forever()
    assert len(attempts) == 3
    assert waits == [1, 2]
