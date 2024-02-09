import logging

from parcelry_common import logging as pcl_logging


def test_setup_sets_level_and_single_handler():
    root = logging.getLogger()
    saved_handlers, saved_level = list(root.handlers), root.level
    try:
        pcl_logging.setup("debug")
        pcl_logging.setup("WARNING")
        assert root.level == logging.WARNING
        assert len(root.handlers) == 1
        assert logging.getLogger("pika").level == logging.WARNING
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)
