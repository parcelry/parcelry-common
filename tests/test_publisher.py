import json

import pytest

from parcelry_common import events
from parcelry_common.errors import PublishError
from parcelry_common.events import Envelope, Publisher

from .fakes import FakeConnection

URL = "amqp://guest:guest@localhost:5672/%2F"


def envelope():
    return Envelope.new("order.confirmed", {"order_id": "o1"}, source="core-api")


def test_publish_is_persistent_and_confirmed(monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(events.pika, "BlockingConnection", lambda params: connection)
    publisher = Publisher(URL)
    message = envelope()
    publisher.publish(message)
    publisher.publish(message, routing_key="custom.key")

    channel = connection.channel_obj
    assert channel.named("exchange_declare") == [
        ("exchange_declare", ("parcelry.events",), {"exchange_type": "topic", "durable": True}),
    ]
    assert len(channel.named("confirm_delivery")) == 1
    first, second = channel.named("basic_publish")
    exchange, routing_key, body, properties = first[1]
    assert (exchange, routing_key) == ("parcelry.events", "order.confirmed")
    assert second[1][1] == "custom.key"
    assert properties.delivery_mode == 2
    assert properties.content_type == "application/json"
    assert properties.message_id == message.id
    doc = json.loads(body)
    assert doc["type"] == doc["event"] == "order.confirmed"
    assert doc["data"] == doc["payload"] == {"order_id": "o1"}


def broken(*args, **kwargs):
    raise events.pika.exceptions.StreamLostError("gone")


def test_publish_reconnects_after_failure(monkeypatch):
    first, second = FakeConnection(), FakeConnection()
    connections = [first, second]
    monkeypatch.setattr(events.pika, "BlockingConnection", lambda params: connections.pop(0))
    first.channel_obj.basic_publish = broken

    publisher = Publisher(URL)
    publisher.publish(envelope())
    assert len(second.channel_obj.named("basic_publish")) == 1
    assert not first.is_open


def test_publish_raises_after_all_attempts(monkeypatch):
    made = []

    def connect(params):
        connection = FakeConnection()
        connection.channel_obj.basic_publish = broken
        made.append(connection)
        return connection

    monkeypatch.setattr(events.pika, "BlockingConnection", connect)
    with pytest.raises(PublishError):
        Publisher(URL).publish(envelope())
    assert len(made) == 3


def test_connect_failure_is_a_publish_error(monkeypatch):
    def connect(params):
        raise events.pika.exceptions.AMQPConnectionError("refused")

    monkeypatch.setattr(events.pika, "BlockingConnection", connect)
    with pytest.raises(PublishError):
        Publisher(URL, attempts=2).publish(envelope())


def test_context_manager_closes(monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(events.pika, "BlockingConnection", lambda params: connection)
    with Publisher(URL) as publisher:
        publisher.publish(envelope())
    assert not connection.is_open
