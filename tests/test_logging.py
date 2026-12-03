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


def test_device_response_is_not_logged_verbatim(requests_mock, caplog):
    """Enabling DEBUG must not put raw account details in log output."""
    from pyflumeng import FlumeAuth, FlumeDeviceList
    from pyflumeng.constants import API_BASE_URL

    from .constants import CONST_FLUME_TOKEN

    auth = FlumeAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    requests_mock.get(
        f"{API_BASE_URL}/users/user_id/devices",
        json={"data": [{"id": "meter", "email": "private-account@example.com"}]},
    )
    with caplog.at_level(logging.DEBUG):
        FlumeDeviceList(auth)
    assert "private-account@example.com" not in caplog.text
