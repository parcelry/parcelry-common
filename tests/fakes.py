"""Stand-ins for pika and requests objects used by the unit tests."""
import json


class FakeMethod(object):
    def __init__(self, delivery_tag=1, routing_key="order.confirmed"):
        self.delivery_tag = delivery_tag
        self.routing_key = routing_key


class FakeProperties(object):
    def __init__(self, headers=None):
        self.headers = headers
        self.content_type = "application/json"
        self.delivery_mode = 2


class FakeChannel(object):
    def __init__(self):
        self.calls = []
        self.is_open = True
        self.is_closed = False

    def _record(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))

    def named(self, name):
        return [call for call in self.calls if call[0] == name]

    def exchange_declare(self, *args, **kwargs):
        self._record("exchange_declare", *args, **kwargs)

    def queue_declare(self, *args, **kwargs):
        self._record("queue_declare", *args, **kwargs)

    def queue_bind(self, *args, **kwargs):
        self._record("queue_bind", *args, **kwargs)

    def basic_qos(self, *args, **kwargs):
        self._record("basic_qos", *args, **kwargs)

    def basic_consume(self, *args, **kwargs):
        self._record("basic_consume", *args, **kwargs)

    def basic_ack(self, *args, **kwargs):
        self._record("basic_ack", *args, **kwargs)

    def basic_reject(self, *args, **kwargs):
        self._record("basic_reject", *args, **kwargs)

    def basic_publish(self, *args, **kwargs):
        self._record("basic_publish", *args, **kwargs)

    def confirm_delivery(self):
        self._record("confirm_delivery")

    def stop_consuming(self):
        self._record("stop_consuming")


class FakeConnection(object):
    def __init__(self):
        self.is_open = True
        self.timers = []
        self.threadsafe_callbacks = []
        self.channel_obj = FakeChannel()

    def channel(self):
        return self.channel_obj

    def call_later(self, delay, callback):
        self.timers.append((delay, callback))

    def add_callback_threadsafe(self, callback):
        self.threadsafe_callbacks.append(callback)

    def process_data_events(self, time_limit=0):
        pass

    def close(self):
        self.is_open = False


class FakeResponse(object):
    def __init__(self, status_code=200, body=None, text=None, reason="OK"):
        self.status_code = status_code
        self.reason = reason
        if text is None:
            text = "" if body is None else json.dumps(body)
        self.content = text.encode("utf-8")

    def json(self):
        return json.loads(self.content.decode("utf-8"))


class FakeSession(object):
    """Returns queued responses; an exception instance in the queue is raised."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def request(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        pass
