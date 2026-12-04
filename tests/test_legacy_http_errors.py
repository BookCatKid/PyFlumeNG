"""HTTP errors remain meaningful when Flume returns malformed bodies."""

import pytest
from requests import Response

from pyflumeng import FlumeAuth, FlumeDeviceList
from pyflumeng.constants import API_BASE_URL
from pyflumeng.utils import FlumeResponseError, flume_response_error

from .constants import CONST_FLUME_TOKEN


@pytest.mark.parametrize(
    "status,body,reason,expected",
    [
        (
            503,
            b"<html>Bad Gateway</html>",
            "Service Unavailable",
            "Service Unavailable",
        ),
        (500, b"{}", "Internal Server Error", "Internal Server Error"),
        (400, b'{"message":"Invalid parameter"}', "Bad Request", "Invalid parameter"),
        (400, b'{"detailed":["Invalid query"]}', "Bad Request", "Invalid query"),
        (429, b"[]", "Too Many Requests", "Too Many Requests"),
        (
            400,
            b'{"detailed":[null,"Invalid field"],"message":"Invalid request"}',
            "Bad Request",
            "Invalid field",
        ),
        (403, b'{"detailed":"Permission denied"}', "Forbidden", "Permission denied"),
        (
            503,
            b'{"detailed":"Backend offline"}',
            "Service Unavailable",
            "Backend offline",
        ),
    ],
)
def test_legacy_response_errors(status, body, reason, expected):
    response = Response()
    response.status_code = status
    response.reason = reason
    response._content = body
    with pytest.raises(FlumeResponseError) as exc:
        flume_response_error("Request failed", response)
    assert f"Response code returned:{status}." in str(exc.value)
    assert f"Error message returned:{expected}." in str(exc.value)


@pytest.mark.parametrize("status", [200, 201, 204])
def test_legacy_http_success(status):
    response = Response()
    response.status_code = status
    flume_response_error("Request failed", response)


def test_device_lookup_preserves_error_type_for_non_json_502(requests_mock):
    auth = FlumeAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    requests_mock.get(
        f"{API_BASE_URL}/users/user_id/devices",
        status_code=502,
        text="<html>Bad Gateway</html>",
        reason="Bad Gateway",
    )
    with pytest.raises(FlumeResponseError) as exc:
        FlumeDeviceList(auth)
    assert "Error message returned:Bad Gateway." in str(exc.value)
