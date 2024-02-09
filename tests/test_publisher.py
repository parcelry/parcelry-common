import json

from parcelry_common import events
from parcelry_common.events import Publisher, decode

from .fakes import FakeConnection


def test_publish_wire_form(monkeypatch):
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
