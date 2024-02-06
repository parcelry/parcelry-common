"""Logging setup shared by the services."""
import logging
import sys

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def setup(level="INFO"):
    """Configure the root logger to write to stderr at ``level``."""
    if isinstance(level, str):
        level = getattr(logging, level.upper(), logging.INFO)
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter(FORMAT))
    root.addHandler(handler)
    root.setLevel(level)
    # pika logs every frame-level hiccup at INFO
    logging.getLogger("pika").setLevel(logging.WARNING)
    return root
