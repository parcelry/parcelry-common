"""Publishing and consuming events on the ``parcelry.events`` exchange."""
import collections
import datetime
import hashlib
import json
import logging
import threading
import time
import uuid

import pika
import pika.exceptions

log = logging.getLogger(__name__)

EXCHANGE = "parcelry.events"
DLX = "parcelry.dlx"
MAX_ATTEMPTS = 5
RETRY_HEADER = "x-retry-count"
MAX_RECONNECT_DELAY = 30

Event = collections.namedtuple("Event", ["id", "type", "data", "occurred_at", "raw"])


class DecodeError(ValueError):
    """The message body is not a Parcelry event."""


def _iso(timestamp):
    moment = datetime.datetime.fromtimestamp(float(timestamp), datetime.timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _derive_id(body):
    # v1 messages carry no id. Hash the body so a redelivered message gets the
    # same id and consumers can still de-duplicate on it.
    return str(uuid.UUID(hashlib.sha1(body).hexdigest()[:32]))


def decode(body):
    """Decode a message body into an :class:`Event`.

    Accepts the v2 envelope (``id``, ``type``, ``occurred_at``, ``data``) and
    the v1 form (``event``, ``timestamp``, ``payload``). When a message carries
    both sets of keys the v2 keys win.
    """
    if isinstance(body, str):
        body = body.encode("utf-8")
    try:
        raw = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise DecodeError("invalid event body: %s" % exc)
    if not isinstance(raw, dict):
        raise DecodeError("event body is not a JSON object")

    event_type = raw.get("type") or raw.get("event")
    if not event_type or not isinstance(event_type, str):
        raise DecodeError("event has no type")

    data = raw.get("data")
    if data is None:
        data = raw.get("payload")
    if data is None:
        data = {}

    event_id = raw.get("id")
    event_id = str(event_id) if event_id else _derive_id(body)

    occurred_at = raw.get("occurred_at")
    if not occurred_at and raw.get("timestamp") is not None:
        try:
            occurred_at = _iso(raw["timestamp"])
        except (TypeError, ValueError, OverflowError, OSError):
            raise DecodeError("invalid timestamp %r" % (raw["timestamp"],))

    return Event(event_id, event_type, data, occurred_at or None, raw)


class Publisher(object):
    """Publishes events in the v1 wire form.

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
        try:
            self._publish(event_type, body, properties)
        except pika.exceptions.AMQPError as exc:
            # the broker drops idle connections; reconnect once and try again
            log.warning("publish failed (%s), reconnecting", exc)
            self.close()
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
    is acked when the handler returns. When it raises, the message is put back
    on the queue until it has been attempted ``max_attempts`` times and is then
    dead-lettered to ``<queue>.dead`` (dropped when ``dead_letter`` is false).
    """

    def __init__(self, amqp_url, queue, bindings, handler, prefetch=10, dead_letter=True,
                 max_attempts=MAX_ATTEMPTS, retry_delay=1.0):
        self.amqp_url = amqp_url
        self.queue = queue
        self.bindings = list(bindings)
        self.handler = handler
        self.prefetch = prefetch
        self.dead_letter = dead_letter
        self.max_attempts = max_attempts
        self.retry_delay = retry_delay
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
        arguments = None
        if self.dead_letter:
            dead_queue = self.queue + ".dead"
            channel.exchange_declare(DLX, exchange_type="fanout", durable=True)
            channel.queue_declare(dead_queue, durable=True)
            channel.queue_bind(dead_queue, DLX)
            arguments = {"x-dead-letter-exchange": DLX}
        channel.queue_declare(self.queue, durable=True, arguments=arguments)
        for routing_key in self.bindings:
            channel.queue_bind(self.queue, EXCHANGE, routing_key=routing_key)

    def _on_message(self, channel, method, properties, body):
        try:
            event = decode(body)
        except DecodeError as exc:
            # retrying will not make it parse
            log.error("rejecting undecodable message on %s: %s", self.queue, exc)
            channel.basic_reject(method.delivery_tag, requeue=False)
            return
        try:
            self.handler(event)
        except Exception:
            log.exception("handler failed for %s %s", event.type, event.id)
            self._retry(channel, method, properties, body)
            return
        channel.basic_ack(method.delivery_tag)

    def _retry(self, channel, method, properties, body):
        # basic_nack(requeue=True) would redeliver immediately and forever, and
        # the broker does not count redeliveries for us. Put a copy carrying a
        # counter header back on the queue instead and ack the original.
        headers = dict(properties.headers or {})
        attempt = int(headers.get(RETRY_HEADER, 0)) + 1
        if attempt >= self.max_attempts:
            log.error("giving up on message after %d attempts (queue %s)", attempt, self.queue)
            channel.basic_reject(method.delivery_tag, requeue=False)
            return
        headers[RETRY_HEADER] = attempt
        properties.headers = headers

        def republish():
            channel.basic_publish("", self.queue, body, properties)
            channel.basic_ack(method.delivery_tag)

        delay = self.retry_delay * attempt
        if delay > 0:
            self._connection.call_later(delay, republish)
        else:
            republish()

    def run_forever(self):
        """Consume until :meth:`stop` is called, reconnecting when the connection drops."""
        delay = 1
        while not self._stopping.is_set():
            try:
                self._connect()
                delay = 1
                if self._stopping.is_set():
                    break
                log.info("consuming from %s", self.queue)
                self._channel.start_consuming()
            except (pika.exceptions.AMQPError, OSError) as exc:
                if self._stopping.is_set():
                    break
                log.warning("connection to broker lost (%r), reconnecting in %ss", exc, delay)
                self._close()
                self._stopping.wait(delay)
                delay = min(delay * 2, MAX_RECONNECT_DELAY)
            else:
                self._close()
        self._close()

    def stop(self):
        """Stop consuming. Safe to call from another thread or a signal handler."""
        self._stopping.set()
        connection = self._connection
        if connection is not None and connection.is_open:
            try:
                connection.add_callback_threadsafe(self._stop_consuming)
            except pika.exceptions.AMQPError:
                pass

    def _stop_consuming(self):
        if self._channel is not None and self._channel.is_open:
            self._channel.stop_consuming()

    def _close(self):
        connection, self._connection, self._channel = self._connection, None, None
        if connection is not None and connection.is_open:
            try:
                connection.close()
            except (pika.exceptions.AMQPError, OSError):
                pass
