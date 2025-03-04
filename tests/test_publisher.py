import json

from parcelry_common import events
from parcelry_common.events import Publisher, decode

from .fakes import FakeConnection


def test_publish_uses_v1_wire_form(monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(events.pika, "BlockingConnection", lambda params: connection)
    publisher = Publisher("amqp://guest:guest@localhost:5672/%2F")
    publisher.publish("order.created", {"order_id": "o1"})

    channel = connection.channel_obj
    assert channel.named("exchange_declare") == [
        ("exchange_declare", ("parcelry.events",), {"exchange_type": "topic", "durable": True}),
    ]
    (_, args, _), = channel.named("basic_publish")
    exchange, routing_key, body, properties = args
    assert (exchange, routing_key) == ("parcelry.events", "order.created")
    assert properties.delivery_mode == 2
    assert properties.content_type == "application/json"
    doc = json.loads(body)
    assert set(doc) == {"event", "timestamp", "payload"}
    assert decode(body).data == {"order_id": "o1"}


def test_publish_reconnects_once(monkeypatch):
    first, second = FakeConnection(), FakeConnection()
    connections = [first, second]
    monkeypatch.setattr(events.pika, "BlockingConnection", lambda params: connections.pop(0))

    def broken(*args, **kwargs):
        raise events.pika.exceptions.StreamLostError("gone")

    first.channel_obj.basic_publish = broken
    publisher = Publisher("amqp://guest:guest@localhost:5672/%2F")
    publisher.publish("order.created", {})
    assert len(second.channel_obj.named("basic_publish")) == 1
    assert not first.is_open
