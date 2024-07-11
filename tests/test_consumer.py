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


def test_declares_topology_with_dead_letter_queue():
    channel = FakeChannel()
    make(lambda e: None)._declare(channel)
    assert channel.named("exchange_declare") == [
        ("exchange_declare", ("parcelry.events",), {"exchange_type": "topic", "durable": True}),
        ("exchange_declare", ("parcelry.dlx",), {"exchange_type": "fanout", "durable": True}),
    ]
    assert channel.named("queue_declare") == [
        ("queue_declare", ("mailer.events.dead",), {"durable": True}),
        ("queue_declare", ("mailer.events",),
         {"durable": True, "arguments": {"x-dead-letter-exchange": "parcelry.dlx"}}),
    ]
    assert channel.named("queue_bind") == [
        ("queue_bind", ("mailer.events.dead", "parcelry.dlx"), {}),
        ("queue_bind", ("mailer.events", "parcelry.events"), {"routing_key": "order.*"}),
        ("queue_bind", ("mailer.events", "parcelry.events"), {"routing_key": "shipment.shipped"}),
    ]


def test_declares_plain_queue_without_dead_letter():
    channel = FakeChannel()
    make(lambda e: None, dead_letter=False)._declare(channel)
    assert len(channel.named("exchange_declare")) == 1
    assert channel.named("queue_declare") == [
        ("queue_declare", ("mailer.events",), {"durable": True, "arguments": None}),
    ]


def test_acks_after_handler_returns():
    seen = []
    channel = FakeChannel()
    make(seen.append)._on_message(channel, FakeMethod(7), FakeProperties(), BODY)
    assert [e.type for e in seen] == ["order.confirmed"]
    assert channel.calls == [("basic_ack", (7,), {})]


def test_undecodable_message_is_rejected_without_calling_handler():
    seen = []
    channel = FakeChannel()
    make(seen.append)._on_message(channel, FakeMethod(3), FakeProperties(), b"nope")
    assert seen == []
    assert channel.calls == [("basic_reject", (3,), {"requeue": False})]


def test_stop_schedules_stop_consuming_on_the_connection_thread():
    consumer = make(lambda e: None)
    consumer._channel = consumer._connection.channel()
    consumer.stop()
    assert consumer._channel.calls == []
    (callback,) = consumer._connection.threadsafe_callbacks
    callback()
    assert consumer._channel.calls == [("stop_consuming", (), {})]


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
