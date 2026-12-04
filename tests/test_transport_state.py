"""Transport calls report their own HTTP results and current rate-limit state."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock

from requests import Response, Session

from pyflumeng import FlumeAuth, FlumeClient
from pyflumeng.rate_limit import RateLimitState

from .constants import CONST_FLUME_TOKEN


def test_overlapping_raw_requests_return_their_own_responses():
    first_parsing = Event()
    resume_first = Event()
    first = Response()
    first.status_code = 200
    second = Response()
    second.status_code = 200
    second._content = b'{"success":true,"data":[]}'

    def parse_first():
        first_parsing.set()
        assert resume_first.wait(5)
        return {"success": True, "data": []}

    first.json = parse_first
    session = Session()
    session.request = Mock(
        side_effect=lambda method, url, **kwargs: (
            first if url.endswith("/first") else second
        )
    )
    auth = FlumeAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    client = FlumeClient(auth, http_session=session)

    with ThreadPoolExecutor(max_workers=2) as executor:
        pending = executor.submit(client.raw_response, "GET", "/first")
        try:
            assert first_parsing.wait(5)
            assert client.raw_response("GET", "/second") is second
            assert client.last_response is second
        finally:
            resume_first.set()
        assert pending.result() is first


def test_retry_after_clears_on_subsequent_response():
    state = RateLimitState(120)
    state.update_from_headers({"Retry-After": "30", "X-RateLimit-Remaining": "0"})
    assert state.retry_after == "30"

    state.update_from_headers({"X-RateLimit-Remaining": "75"})
    assert state.remaining == 75
    assert state.retry_after is None


def test_non_json_401_refreshes_and_retries(requests_mock):
    """An expired token response should refresh even when the body is HTML."""
    from pyflumeng.constants import API_BASE_URL, URL_OAUTH_TOKEN

    auth = FlumeAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/{auth.user_id}"
    requests_mock.get(
        url,
        [
            {"status_code": 401, "text": "<html>expired</html>"},
            {"json": {"success": True, "data": [{"id": auth.user_id}]}},
        ],
    )
    requests_mock.post(URL_OAUTH_TOKEN, json={"data": [dict(CONST_FLUME_TOKEN)]})

    result = FlumeClient(auth).request("GET", f"/users/{auth.user_id}")

    assert result["success"] is True
    assert requests_mock.call_count == 3
    assert [request.method for request in requests_mock.request_history] == [
        "GET",
        "POST",
        "GET",
    ]


def test_non_json_429_preserves_rate_limit_error(requests_mock):
    """Rate-limit errors do not depend on a JSON response envelope."""
    import pytest

    from pyflumeng.constants import API_BASE_URL
    from pyflumeng.errors import FlumeRateLimitError

    auth = FlumeAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    requests_mock.get(
        f"{API_BASE_URL}/users/{auth.user_id}",
        status_code=429,
        text="Too Many Requests",
        headers={"Retry-After": "19"},
    )
    with pytest.raises(FlumeRateLimitError) as error:
        FlumeClient(auth).get_user()

    assert error.value.status_code == 429
    assert error.value.retry_after == "19"
