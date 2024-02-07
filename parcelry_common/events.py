"""Publishing and consuming events on the ``parcelry.events`` exchange."""
import collections
import datetime
import hashlib
import json
import logging
import threading
import time

import pika
import pika.exceptions

log = logging.getLogger(__name__)

EXCHANGE = "parcelry.events"

Event = collections.namedtuple("Event", ["id", "type", "data", "occurred_at", "raw"])


class DecodeError(ValueError):
    """The message body is not a Parcelry event."""


def _iso(timestamp):
    moment = datetime.datetime.fromtimestamp(float(timestamp), datetime.timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _derive_id(body):
    # Messages carry no id. Hash the body so a redelivered message gets the
    # same id and consumers can still de-duplicate on it.
    return hashlib.sha1(body).hexdigest()


def decode(body):
    """Decode a message body into an :class:`Event`."""
    if isinstance(body, str):
        body = body.encode("utf-8")
    try:
        raw = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise DecodeError("invalid event body: %s" % exc)
    if not isinstance(raw, dict):
        raise DecodeError("event body is not a JSON object")

    event_type = raw.get("event")
    if not event_type or not isinstance(event_type, str):
        raise DecodeError("event has no type")

    data = raw.get("payload")
    if data is None:
        data = {}

    event_id = _derive_id(body)

    occurred_at = None
    if raw.get("timestamp") is not None:
        try:
            occurred_at = _iso(raw["timestamp"])
        except (TypeError, ValueError, OverflowError, OSError):
            raise DecodeError("invalid timestamp %r" % (raw["timestamp"],))

    return Event(event_id, event_type, data, occurred_at, raw)


class Publisher(object):
    """Publishes events to ``parcelry.events``.

    Not thread-safe; use one publisher per thread.
    """

    def __init__(self, amqp_url):
        self.amqp_url = amqp_url
        self._connection = None
        self._channel = None

    def _connect(self):
        self._connection = pika.BlockingConnection(pika.URLParameters(self.amqp_url))
        self._channel = self._connection.channel()
        self._channel.exchange_declare(EXCHANGE, exchange_type="topic", durable=True)

    def publish(self, event_type, payload):
        body = json.dumps({"event": event_type, "timestamp": time.time(), "payload": payload})
        properties = pika.BasicProperties(content_type="application/json", delivery_mode=2)
        self._publish(event_type, body, properties)

    def _publish(self, routing_key, body, properties):
        if self._channel is None or self._channel.is_closed:
            self._connect()
        self._channel.basic_publish(EXCHANGE, routing_key, body, properties)

    def close(self):
        connection, self._connection, self._channel = self._connection, None, None
        if connection is not None and connection.is_open:
            try:
                connection.close()
            except pika.exceptions.AMQPError:
                pass


class Consumer(object):
    """Consumes events from a durable queue bound to ``parcelry.events``.

    ``handler`` is called with an :class:`Event` for every message. The message
    is acked when the handler returns. When it raises, the message is requeued.
    """

    def __init__(self, amqp_url, queue, bindings, handler, prefetch=10):
        self.amqp_url = amqp_url
        self.queue = queue
        self.bindings = list(bindings)
        self.handler = handler
        self.prefetch = prefetch
        self._connection = None
        self._channel = None
        self._stopping = threading.Event()

    def _connect(self):
        self._connection = pika.BlockingConnection(pika.URLParameters(self.amqp_url))
        self._channel = self._connection.channel()
        self._declare(self._channel)
        self._channel.basic_qos(prefetch_count=self.prefetch)
        self._channel.basic_consume(self.queue, self._on_message)

    def _declare(self, channel):
        channel.exchange_declare(EXCHANGE, exchange_type="topic", durable=True)
        channel.queue_declare(self.queue, durable=True)
        for routing_key in self.bindings:
            channel.queue_bind(self.queue, EXCHANGE, routing_key=routing_key)

    def _on_message(self, channel, method, properties, body):
        try:
            self.handler(decode(body))
        except Exception:
            log.exception("handler failed for message on %s", self.queue)
            channel.basic_nack(method.delivery_tag, requeue=True)
            return
        channel.basic_ack(method.delivery_tag)

    def run_forever(self):
        """Consume until :meth:`stop` is called."""
        self._connect()
        log.info("consuming from %s", self.queue)
        try:
            self._channel.start_consuming()
        finally:
            self._close()

    def stop(self):
        """Stop consuming."""
        self._stopping.set()
        if self._channel is not None and self._channel.is_open:
            self._channel.stop_consuming()

    def _close(self):
        connection, self._connection, self._channel = self._connection, None, None
        if connection is not None and connection.is_open:
            try:
                connection.close()
            except (pika.exceptions.AMQPError, OSError):
                pass
