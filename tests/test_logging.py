import io
import json
import logging

from parcelry_common import logging as pcl_logging


def configured(**kwargs):
    stream = io.StringIO()
    root = logging.getLogger()
    saved = list(root.handlers), root.level
    pcl_logging.setup(stream=stream, **kwargs)
    return stream, saved


def restore(saved):
    root = logging.getLogger()
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])


def test_json_lines_with_extra_fields():
    stream, saved = configured(level="info", service="core-api")
    try:
        logging.getLogger("orders").info("order %s confirmed", "PO-000042", extra={"order_id": "o1"})
        logging.getLogger("orders").debug("hidden")
    finally:
        restore(saved)
    (line,) = stream.getvalue().splitlines()
    doc = json.loads(line)
    assert doc["msg"] == "order PO-000042 confirmed"
    assert doc["level"] == "info"
    assert doc["logger"] == "orders"
    assert doc["service"] == "core-api"
    assert doc["order_id"] == "o1"
    assert doc["ts"].endswith("Z")


def test_exception_is_included():
    stream, saved = configured()
    try:
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            logging.getLogger("x").exception("failed")
    finally:
        restore(saved)
    doc = json.loads(stream.getvalue())
    assert "RuntimeError: boom" in doc["exc"]


def test_plain_format():
    stream, saved = configured(json_logs=False)
    try:
        logging.getLogger("x").warning("careful")
    finally:
        restore(saved)
    assert "WARNING x: careful" in stream.getvalue()
