import pytest

from parcelry_common import events
from parcelry_common.events import Consumer, Envelope

from .fakes import FakeChannel, FakeConnection, FakeMethod, FakeProperties

BODY = Envelope.new("order.confirmed", {"order_id": "o1"}, source="core-api").to_json().encode()


def make(handler, **kwargs):
    kwargs.setdefault("retry_delay", 0)
    consumer = Consumer("amqp://unused", "core.events", ["shipment.*", "reservation.expired"], handler, **kwargs)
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
        ("queue_declare", ("core.events.dead",), {"durable": True}),
        ("queue_declare", ("core.events",),
         {"durable": True, "arguments": {"x-dead-letter-exchange": "parcelry.dlx"}}),
    ]
    assert channel.named("queue_bind") == [
        ("queue_bind", ("core.events.dead", "parcelry.dlx"), {}),
        ("queue_bind", ("core.events", "parcelry.events"), {"routing_key": "shipment.*"}),
        ("queue_bind", ("core.events", "parcelry.events"), {"routing_key": "reservation.expired"}),
    ]


def test_declares_plain_queue_without_dead_letter():
    channel = FakeChannel()
    make(lambda e: None, dead_letter=False)._declare(channel)
    assert len(channel.named("exchange_declare")) == 1
    assert channel.named("queue_declare") == [
        ("queue_declare", ("core.events",), {"durable": True, "arguments": None}),
    ]


def test_acks_after_handler_returns():
    seen = []
    channel = FakeChannel()
    make(seen.append)._on_message(channel, FakeMethod(7), FakeProperties(), BODY)
    assert [type(e) for e in seen] == [Envelope]
    assert seen[0].type == "order.confirmed"
    assert seen[0].source == "core-api"
    assert channel.calls == [("basic_ack", (7,), {})]


def test_undecodable_message_is_rejected_without_calling_handler():
    seen = []
    channel = FakeChannel()
    make(seen.append)._on_message(channel, FakeMethod(3), FakeProperties(), b"nope")
    assert seen == []
    assert channel.calls == [("basic_reject", (3,), {"requeue": False})]


def failing(event):
    raise RuntimeError("boom")


def test_failed_message_is_republished_with_retry_header():
    channel = FakeChannel()
    make(failing)._on_message(channel, FakeMethod(1), FakeProperties(headers={"keep": "me"}), BODY)
    publish, ack = channel.calls
    assert publish[0] == "basic_publish"
    exchange, routing_key, body, properties = publish[1]
    assert (exchange, routing_key, body) == ("", "core.events", BODY)
    assert properties.headers == {"keep": "me", events.RETRY_HEADER: 1}
    assert ack == ("basic_ack", (1,), {})


def test_retry_counter_increments():
    channel = FakeChannel()
    props = FakeProperties(headers={events.RETRY_HEADER: 2})
    make(failing)._on_message(channel, FakeMethod(1), props, BODY)
    assert channel.named("basic_publish")[0][1][3].headers[events.RETRY_HEADER] == 3


def test_fifth_failure_dead_letters():
    channel = FakeChannel()
    props = FakeProperties(headers={events.RETRY_HEADER: 4})
    make(failing)._on_message(channel, FakeMethod(9), props, BODY)
    assert channel.calls == [("basic_reject", (9,), {"requeue": False})]


def test_retry_is_delayed_on_the_connection_timer():
    channel = FakeChannel()
    consumer = make(failing, retry_delay=2.0)
    consumer._on_message(channel, FakeMethod(1), FakeProperties(headers={events.RETRY_HEADER: 1}), BODY)
    assert channel.calls == []
    (delay, callback), = consumer._connection.timers
    assert delay == pytest.approx(4.0)
    callback()
    assert [c[0] for c in channel.calls] == ["basic_publish", "basic_ack"]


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
