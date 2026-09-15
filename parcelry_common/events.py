"""The event envelope, and publishing/consuming it on ``parcelry.events``."""
from __future__ import annotations

import datetime
import hashlib
import json
import logging
import re
import threading
import uuid
import warnings
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, Optional, Union

import pika
import pika.exceptions

from parcelry_common.errors import DecodeError, PublishError

log = logging.getLogger(__name__)

EXCHANGE = "parcelry.events"
DLX = "parcelry.dlx"
ENVELOPE_VERSION = 2
MAX_ATTEMPTS = 5
RETRY_HEADER = "x-retry-count"
MAX_RECONNECT_DELAY = 30

_TIME_RE = re.compile(
    r"^(\d{4})-(\d\d)-(\d\d)[Tt ](\d\d):(\d\d):(\d\d)(?:\.(\d+))?\s*([Zz]|[+-]\d\d:?\d\d)?$"
)


def _format_time(moment: datetime.datetime) -> str:
    moment = moment.astimezone(datetime.timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def parse_time(value: str) -> datetime.datetime:
    """Parse an ISO-8601 timestamp as found in ``occurred_at`` into an aware datetime.

    Publishers in other languages emit anything from zero to nine fractional
    digits, which ``datetime.fromisoformat`` does not accept before 3.11.
    """
    match = _TIME_RE.match(value.strip()) if isinstance(value, str) else None
    if not match:
        raise ValueError(f"not an ISO-8601 timestamp: {value!r}")
    year, month, day, hour, minute, second, fraction, zone = match.groups()
    micro = int((fraction or "0")[:6].ljust(6, "0"))
    if zone in (None, "Z", "z"):
        tz = datetime.timezone.utc
    else:
        sign = -1 if zone[0] == "-" else 1
        digits = zone[1:].replace(":", "")
        tz = datetime.timezone(sign * datetime.timedelta(hours=int(digits[:2]), minutes=int(digits[2:])))
    return datetime.datetime(int(year), int(month), int(day), int(hour), int(minute), int(second), micro, tz)


@dataclass
class Envelope:
    """One event. ``occurred_at`` is an ISO-8601 UTC string."""

    id: str
    type: str
    data: Dict[str, Any]
    occurred_at: str
    source: Optional[str] = None
    correlation_id: Optional[str] = None
    version: int = ENVELOPE_VERSION
    raw: Optional[Dict[str, Any]] = field(default=None, repr=False, compare=False)

    @classmethod
    def new(cls, type: str, data: Dict[str, Any], source: str, correlation_id: Optional[str] = None) -> "Envelope":
        return cls(
            id=str(uuid.uuid4()),
            type=type,
            data=data,
            occurred_at=_format_time(datetime.datetime.now(datetime.timezone.utc)),
            source=source,
            correlation_id=correlation_id,
        )

    def to_dict(self) -> Dict[str, Any]:
        doc: Dict[str, Any] = {
            "id": self.id,
            "type": self.type,
            "version": ENVELOPE_VERSION,
            "occurred_at": self.occurred_at,
            "source": self.source,
            "correlation_id": self.correlation_id,
            "data": self.data,
        }
        # TODO(PLAT-412): drop the v1 keys once notifications is off parcelry-common 1.x
        doc["event"] = self.type
        doc["timestamp"] = parse_time(self.occurred_at).timestamp()
        doc["payload"] = self.data
        return doc

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), separators=(",", ":"))

    @classmethod
    def from_json(cls, body: Union[bytes, str]) -> "Envelope":
        """Read an envelope; v1 messages (``event``/``timestamp``/``payload``) are accepted too."""
        if isinstance(body, str):
            body = body.encode("utf-8")
        try:
            raw = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise DecodeError(f"invalid event body: {exc}") from None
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
        if not event_id:
            # v1 messages have no id; derive one that survives redelivery
            event_id = uuid.UUID(hashlib.sha1(body).hexdigest()[:32])

        occurred_at = raw.get("occurred_at")
        if not occurred_at:
            moment = datetime.datetime.now(datetime.timezone.utc)
            if raw.get("timestamp") is not None:
                try:
                    moment = datetime.datetime.fromtimestamp(float(raw["timestamp"]), datetime.timezone.utc)
                except (TypeError, ValueError, OverflowError, OSError):
                    raise DecodeError(f"invalid timestamp {raw['timestamp']!r}") from None
            occurred_at = _format_time(moment)

        version = raw.get("version")
        if not isinstance(version, int):
            version = ENVELOPE_VERSION if "type" in raw else 1

        return cls(
            id=str(event_id),
            type=event_type,
            data=data,
            occurred_at=occurred_at,
            source=raw.get("source"),
            correlation_id=raw.get("correlation_id"),
            version=version,
            raw=raw,
        )


def decode(body: Union[bytes, str]) -> Envelope:
    """Deprecated 1.x name for :meth:`Envelope.from_json`."""
    warnings.warn("events.decode() is deprecated, use Envelope.from_json()", DeprecationWarning, stacklevel=2)
    return Envelope.from_json(body)


class Publisher:
    """Publishes envelopes to ``parcelry.events`` with publisher confirms.

    The connection is opened on first use and re-opened when a publish fails.
    Not thread-safe; use one publisher per thread.
    """

    def __init__(self, amqp_url: str, attempts: int = 3):
        self.amqp_url = amqp_url
        self.attempts = attempts
        self._connection: Optional[pika.BlockingConnection] = None
        self._channel = None

    def _connect(self) -> None:
        self._connection = pika.BlockingConnection(pika.URLParameters(self.amqp_url))
        self._channel = self._connection.channel()
        self._channel.exchange_declare(EXCHANGE, exchange_type="topic", durable=True)
        self._channel.confirm_delivery()

    def publish(self, envelope: Envelope, routing_key: Optional[str] = None) -> None:
        """Publish and wait for the broker to confirm. Raises :class:`PublishError`."""
        body = envelope.to_json().encode("utf-8")
        properties = pika.BasicProperties(
            content_type="application/json",
            delivery_mode=2,
            message_id=envelope.id,
            type=envelope.type,
        )
        last_error: Optional[Exception] = None
        for attempt in range(1, self.attempts + 1):
            try:
                if self._channel is None or self._channel.is_closed:
                    self._connect()
                else:
                    # services publish in bursts; this keeps heartbeats flowing in between
                    self._connection.process_data_events(time_limit=0)
                self._channel.basic_publish(EXCHANGE, routing_key or envelope.type, body, properties)
                return
            except (pika.exceptions.AMQPError, OSError) as exc:
                last_error = exc
                log.warning("publish of %s failed (%r), attempt %d/%d", envelope.type, exc, attempt, self.attempts)
                self.close()
        raise PublishError(f"could not publish {envelope.type} {envelope.id}: {last_error!r}") from last_error

    def close(self) -> None:
        connection, self._connection, self._channel = self._connection, None, None
        if connection is not None and connection.is_open:
            try:
                connection.close()
            except (pika.exceptions.AMQPError, OSError):
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()


class Consumer:
    """Consumes envelopes from a durable queue bound to ``parcelry.events``.

    ``handler`` is called with an :class:`Envelope` for every message and the
    message is acked when it returns. When it raises, the message goes back on
    the queue until it has been attempted ``max_attempts`` times and is then
    dead-lettered to ``<queue>.dead`` (dropped when ``dead_letter`` is false).

    A message can be delivered more than once; de-duplicating on
    ``envelope.id`` is up to the handler.
    """

    def __init__(
        self,
        amqp_url: str,
        queue: str,
        bindings: Iterable[str],
        handler: Callable[[Envelope], None],
        prefetch: int = 10,
        dead_letter: bool = True,
        max_attempts: int = MAX_ATTEMPTS,
        retry_delay: float = 1.0,
    ):
        self.amqp_url = amqp_url
        self.queue = queue
        self.bindings = list(bindings)
        self.handler = handler
        self.prefetch = prefetch
        self.dead_letter = dead_letter
        self.max_attempts = max_attempts
        self.retry_delay = retry_delay
        self._connection: Optional[pika.BlockingConnection] = None
        self._channel = None
        self._stopping = threading.Event()

    def _connect(self) -> None:
        self._connection = pika.BlockingConnection(pika.URLParameters(self.amqp_url))
        self._channel = self._connection.channel()
        self._declare(self._channel)
        self._channel.basic_qos(prefetch_count=self.prefetch)
        self._channel.basic_consume(self.queue, self._on_message)

    def _declare(self, channel) -> None:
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

    def _on_message(self, channel, method, properties, body: bytes) -> None:
        try:
            envelope = Envelope.from_json(body)
        except DecodeError as exc:
            # retrying will not make it parse
            log.error("rejecting undecodable message on %s: %s", self.queue, exc)
            channel.basic_reject(method.delivery_tag, requeue=False)
            return
        try:
            self.handler(envelope)
        except Exception:
            log.exception("handler failed for %s %s", envelope.type, envelope.id)
            self._retry(channel, method, properties, body)
            return
        channel.basic_ack(method.delivery_tag)

    def _retry(self, channel, method, properties, body: bytes) -> None:
        # The broker does not count redeliveries of a nacked message, so put a
        # copy carrying a counter header back on the queue and ack the original.
        headers = dict(properties.headers or {})
        attempt = int(headers.get(RETRY_HEADER, 0)) + 1
        if attempt >= self.max_attempts:
            log.error("giving up on message after %d attempts (queue %s)", attempt, self.queue)
            channel.basic_reject(method.delivery_tag, requeue=False)
            return
        headers[RETRY_HEADER] = attempt
        properties.headers = headers

        def republish() -> None:
            channel.basic_publish("", self.queue, body, properties)
            channel.basic_ack(method.delivery_tag)

        delay = self.retry_delay * attempt
        if delay > 0:
            self._connection.call_later(delay, republish)
        else:
            republish()

    def run_forever(self) -> None:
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

    def stop(self) -> None:
        """Stop consuming. Safe to call from another thread or a signal handler."""
        self._stopping.set()
        connection = self._connection
        if connection is not None and connection.is_open:
            try:
                connection.add_callback_threadsafe(self._stop_consuming)
            except pika.exceptions.AMQPError:
                pass

    def _stop_consuming(self) -> None:
        if self._channel is not None and self._channel.is_open:
            self._channel.stop_consuming()

    def _close(self) -> None:
        connection, self._connection, self._channel = self._connection, None, None
        if connection is not None and connection.is_open:
            try:
                connection.close()
            except (pika.exceptions.AMQPError, OSError):
                pass
