"""Library logging respects host application configuration."""

import logging

from pyflumeng.utils import configure_logger


def test_configure_logger_preserves_application_configuration():
    """Repeated setup must not change logger level, handlers, or propagation."""
    logger = logging.getLogger("pyflumeng.test_logging")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    handler = logging.NullHandler()
    logger.addHandler(handler)
    try:
        assert configure_logger(logger.name) is logger
        assert configure_logger(logger.name) is logger
        assert logger.level == logging.DEBUG
        assert logger.propagate is False
        assert logger.handlers == [handler]
    finally:
        logger.removeHandler(handler)
        logger.setLevel(logging.NOTSET)
        logger.propagate = True
