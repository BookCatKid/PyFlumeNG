"""HTTP errors remain meaningful when Flume returns malformed bodies."""

import pytest
from requests import Response

from pyflumeng import FlumeAuth, FlumeDeviceList
from pyflumeng.constants import API_BASE_URL
from pyflumeng.utils import FlumeResponseError, flume_response_error

from .constants import CONST_FLUME_TOKEN


@pytest.mark.parametrize(
    "status,body,expected",
    [
        (503, b"<html>Bad Gateway</html>", "503"),
        (500, b"{}", "500"),
        (400, b'{"message":"Invalid parameter"}', "Invalid parameter"),
        (400, b'{"detailed":["Invalid query"]}', "Invalid query"),
        (429, b"[]", "429"),
    ],
)
def test_legacy_response_errors(status, body, expected):
    response = Response()
    response.status_code = status
    response._content = body
    with pytest.raises(FlumeResponseError, match=expected):
        flume_response_error("Request failed", response)


def test_legacy_http_success():
    response = Response()
    response.status_code = 200
    flume_response_error("Request failed", response)


def test_device_lookup_preserves_error_type_for_non_json_502(requests_mock):
    auth = FlumeAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    requests_mock.get(
        f"{API_BASE_URL}/users/user_id/devices",
        status_code=502,
        text="<html>Bad Gateway</html>",
    )
    with pytest.raises(FlumeResponseError, match="502"):
        FlumeDeviceList(auth)
