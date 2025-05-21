"""Runs against a real broker. Skipped unless AMQP_URL is set."""
import json
import os
import socket
import threading
import time
import uuid

import pika
import pytest

from parcelry_common.events import DLX, EXCHANGE, Consumer, Envelope, Publisher

AMQP_URL = os.environ.get("AMQP_URL")
pytestmark = pytest.mark.skipif(not AMQP_URL, reason="AMQP_URL not set")


@pytest.fixture
def queue():
    name = "test.%s" % uuid.uuid4().hex[:12]
    yield name
    connection = pika.BlockingConnection(pika.URLParameters(AMQP_URL))
    channel = connection.channel()
    channel.queue_delete(name)
    channel.queue_delete(name + ".dead")
    connection.close()


@pytest.fixture
def running():
    started = []

    def start(consumer):
        thread = threading.Thread(target=consumer.run_forever)
        thread.daemon = True
        thread.start()
        started.append((consumer, thread))
        return consumer

    yield start
    for consumer, thread in started:
        consumer.stop()
        thread.join(10)
        assert not thread.is_alive()


def wait_for(predicate, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def wait_bound(queue, timeout=10):
    """Wait until the consumer has declared its queue."""
    connection = pika.BlockingConnection(pika.URLParameters(AMQP_URL))
    try:
        deadline = time.time() + timeout
        while time.time() < deadline:
            channel = connection.channel()
            try:
                if channel.queue_declare(queue, passive=True).method.consumer_count:
                    return
            except pika.exceptions.ChannelClosedByBroker:
                pass
            time.sleep(0.05)
        raise AssertionError("consumer did not start")
    finally:
        connection.close()


def raw_publish(routing_key, doc):
    connection = pika.BlockingConnection(pika.URLParameters(AMQP_URL))
    channel = connection.channel()
    channel.basic_publish(
        EXCHANGE, routing_key, json.dumps(doc),
        pika.BasicProperties(content_type="application/json", delivery_mode=2),
    )
    connection.close()


def test_publish_and_consume(queue, running):
    key = "it.%s" % uuid.uuid4().hex[:8]
    seen = []
    running(Consumer(AMQP_URL, queue, [key], seen.append))
    wait_bound(queue)

    sent = Envelope.new(key, {"order_id": "o1"}, source="core-api", correlation_id="req-1")
    with Publisher(AMQP_URL) as publisher:
        publisher.publish(sent)

    assert wait_for(lambda: seen)
    assert seen[0] == sent
    assert seen[0].raw["event"] == key
    assert seen[0].raw["payload"] == {"order_id": "o1"}


def test_publish_without_bound_queue_is_confirmed():
    with Publisher(AMQP_URL) as publisher:
        publisher.publish(Envelope.new("it.nobody.listens", {}, source="core-api"))


def test_publisher_reconnects_when_connection_is_lost(queue, running):
    key = "it.%s" % uuid.uuid4().hex[:8]
    seen = []
    running(Consumer(AMQP_URL, queue, [key], seen.append))
    wait_bound(queue)

    with Publisher(AMQP_URL) as publisher:
        publisher.publish(Envelope.new(key, {"n": 1}, source="core-api"))
        publisher._connection._impl._transport._sock.shutdown(socket.SHUT_RDWR)
        publisher.publish(Envelope.new(key, {"n": 2}, source="core-api"))

    assert wait_for(lambda: len(seen) == 2)
    assert [e.data["n"] for e in seen] == [1, 2]


def test_consumes_v2_only_and_v1_messages(queue, running):
    key = "it.%s" % uuid.uuid4().hex[:8]
    seen = []
    running(Consumer(AMQP_URL, queue, [key], seen.append))
    wait_bound(queue)

    event_id = str(uuid.uuid4())
    raw_publish(key, {
        "id": event_id, "type": key, "version": 2, "occurred_at": "2026-12-01T10:00:00Z",
        "source": "shipping", "correlation_id": None, "data": {"shipment_id": "s1"},
    })
    raw_publish(key, {"event": key, "timestamp": time.time(), "payload": {"legacy": True}})

    assert wait_for(lambda: len(seen) == 2)
    assert (seen[0].id, seen[0].type, seen[0].data) == (event_id, key, {"shipment_id": "s1"})
    assert seen[0].source == "shipping"
    assert (seen[1].type, seen[1].data, seen[1].version) == (key, {"legacy": True}, 1)


def test_failing_handler_is_retried_five_times_then_dead_lettered(queue, running):
    key = "it.%s" % uuid.uuid4().hex[:8]
    attempts = []

    def handler(event):
        attempts.append(event.id)
        raise RuntimeError("boom")

    running(Consumer(AMQP_URL, queue, [key], handler, retry_delay=0.05))
    wait_bound(queue)
    with Publisher(AMQP_URL) as publisher:
        publisher.publish(Envelope.new(key, {"n": 1}, source="core-api"))

    connection = pika.BlockingConnection(pika.URLParameters(AMQP_URL))
    channel = connection.channel()
    dead = []

    def poll_dead():
        method, properties, body = channel.basic_get(queue + ".dead", auto_ack=True)
        if method is not None:
            dead.append((properties, body))
        return dead

    try:
        assert wait_for(poll_dead)
    finally:
        connection.close()

    assert len(attempts) == 5
    assert len(set(attempts)) == 1
    properties, body = dead[0]
    assert json.loads(body)["data"] == {"n": 1}
    assert properties.headers["x-retry-count"] == 4
    assert properties.headers["x-death"][0]["exchange"] == ""
    assert DLX == "parcelry.dlx"
    time.sleep(0.3)
    assert len(attempts) == 5


def test_recovers_after_failure(queue, running):
    key = "it.%s" % uuid.uuid4().hex[:8]
    calls = []

    def handler(event):
        calls.append(event)
        if len(calls) < 3:
            raise RuntimeError("not yet")

    running(Consumer(AMQP_URL, queue, [key], handler, retry_delay=0.05))
    wait_bound(queue)
    raw_publish(key, {"event": key, "timestamp": time.time(), "payload": {}})

    assert wait_for(lambda: len(calls) == 3)
    time.sleep(0.3)
    assert len(calls) == 3


def test_consumer_reconnects_when_connection_is_closed(queue, running):
    key = "it.%s" % uuid.uuid4().hex[:8]
    seen = []
    consumer = running(Consumer(AMQP_URL, queue, [key], seen.append))
    wait_bound(queue)

    # cut the TCP stream underneath the consumer
    first = consumer._connection
    first._impl._transport._sock.shutdown(socket.SHUT_RDWR)
    assert wait_for(lambda: consumer._connection not in (None, first))
    wait_bound(queue, timeout=15)
    raw_publish(key, {"event": key, "timestamp": time.time(), "payload": {"after": "reconnect"}})

    assert wait_for(lambda: seen)
    assert seen[0].data == {"after": "reconnect"}
