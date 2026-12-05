"""Library logging respects host application configuration."""

import logging
from importlib import reload

from pyflumeng import client


def test_import_preserves_application_logging():
    """Importing a module must not change its logger configuration."""
    logger = logging.getLogger(client.__name__)
    previous_level = logger.level
    handler = logging.NullHandler()
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        reload(client)
        assert logger.level == logging.DEBUG
        assert logger.handlers == [handler]
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)


def test_device_response_is_not_logged_verbatim(requests_mock, caplog):
    """Enabling DEBUG must not put raw account details in log output."""
    from pyflumeng import FlumeClient, PersonalAuth
    from pyflumeng.constants import API_BASE_URL

    from .constants import CONST_FLUME_TOKEN

    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    requests_mock.get(
        f"{API_BASE_URL}/users/user_id/devices",
        json={"data": [{"id": "meter", "email": "private-account@example.com"}]},
    )
    with caplog.at_level(logging.DEBUG):
        FlumeClient(auth).list_devices()
    assert "private-account@example.com" not in caplog.text
