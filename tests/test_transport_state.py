"""Transport calls report their own HTTP results and current rate-limit state."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock

import pytest
from requests import Response, Session

from pyflumeng import FlumeClient, PersonalAuth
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
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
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


@pytest.mark.parametrize(
    "external_url",
    (
        "https://external.invalid.example/records?offset=2",
        "http://api.flumewater.com/records?offset=2",
        "https://api.flumewater.com:8443/records?offset=2",
        "https://api.flumewater.com.external.invalid/records?offset=2",
    ),
)
def test_pagination_does_not_send_bearer_tokens_to_other_origins(
    requests_mock, external_url
):
    from pyflumeng.constants import API_BASE_URL
    from pyflumeng.errors import FlumeResponseError

    first_url = API_BASE_URL + "/users/user_id/devices"
    requests_mock.get(
        first_url,
        json={"data": [{"id": "meter"}], "pagination": {"next": external_url}},
    )
    requests_mock.get(external_url, json={"data": []})
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)

    with pytest.raises(FlumeResponseError, match="API origin"):
        FlumeClient(auth).list_devices()

    assert len(requests_mock.request_history) == 1
    assert requests_mock.last_request.url.startswith(first_url)


@pytest.mark.parametrize("port", ["", ":443"])
def test_same_origin_absolute_pagination_links_work(requests_mock, port):
    from pyflumeng.constants import API_BASE_URL

    url = API_BASE_URL + "/users/user_id/devices"
    next_url = f"{API_BASE_URL}{port}/users/user_id/devices?offset=1&limit=1"
    requests_mock.get(url, json={"data": [{"id": 1}], "pagination": {"next": next_url}})
    requests_mock.get(next_url, json={"data": [{"id": 2}]})
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)

    assert [device.id for device in FlumeClient(auth).list_devices()] == [1, 2]
    assert len(requests_mock.request_history) == 2


def test_non_json_401_refreshes_and_retries(requests_mock):
    """An expired token response should refresh even when the body is HTML."""
    from pyflumeng.constants import API_BASE_URL, URL_OAUTH_TOKEN

    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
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


def test_second_401_is_an_auth_and_http_error(requests_mock):
    """Preserve the final response when refreshed credentials are rejected."""
    from pyflumeng import FlumeAuthError, FlumeHTTPError
    from pyflumeng.constants import API_BASE_URL, URL_OAUTH_TOKEN

    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    endpoint = f"/users/{auth.user_id}"
    requests_mock.get(
        f"{API_BASE_URL}{endpoint}",
        [{"status_code": 401}, {"status_code": 401, "json": {"code": 42}}],
    )
    refresh = requests_mock.post(
        URL_OAUTH_TOKEN, json={"data": [dict(CONST_FLUME_TOKEN)]}
    )

    with pytest.raises(FlumeAuthError) as exc:
        FlumeClient(auth).request("GET", endpoint)

    assert isinstance(exc.value, FlumeHTTPError)
    assert exc.value.status_code == 401
    assert exc.value.code == 42
    assert refresh.call_count == 1


def test_non_json_429_preserves_rate_limit_error(requests_mock):
    """Rate-limit errors do not depend on a JSON response envelope."""
    from pyflumeng.constants import API_BASE_URL
    from pyflumeng.errors import FlumeRateLimitError

    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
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


def test_concurrent_401_reuses_single_rotated_refresh_token(requests_mock):
    """Both rejected requests reuse one real refresh-token rotation."""
    from datetime import datetime, timedelta, timezone
    from threading import Barrier

    import jwt

    from pyflumeng.constants import URL_OAUTH_TOKEN

    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    original_access = auth.token["access_token"]
    renewed_access = jwt.encode(
        {
            "user_id": auth.user_id,
            "exp": int((datetime.now(timezone.utc) + timedelta(hours=4)).timestamp()),
        },
        "test-key-long-enough-for-hmac-sha256",
        algorithm="HS256",
    )
    barrier = Barrier(2)
    attempts = []

    def read(method, url, **kwargs):
        if kwargs["headers"]["authorization"] == f"Bearer {original_access}":
            barrier.wait(timeout=5)
            response = Response()
            response.status_code = 401
            response._content = b"Expired token"
            return response
        assert kwargs["headers"]["authorization"] == f"Bearer {renewed_access}"
        response = Response()
        response.status_code = 200
        response._content = b'{"success":true,"data":[]}'
        return response

    def refresh(request, context):
        attempts.append(request.json()["refresh_token"])
        assert attempts == [CONST_FLUME_TOKEN["refresh_token"]]
        return {
            "data": [
                dict(
                    CONST_FLUME_TOKEN,
                    access_token=renewed_access,
                    refresh_token="rotated",
                )
            ]
        }

    session = Session()
    session.request = Mock(side_effect=read)
    requests_mock.post(URL_OAUTH_TOKEN, json=refresh)
    client = FlumeClient(auth, http_session=session)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda _: client.request("GET", f"/users/{auth.user_id}"), range(2)
            )
        )

    assert all(result["success"] for result in results)
    assert attempts == [CONST_FLUME_TOKEN["refresh_token"]]


def test_401_retries_replayable_request_bodies(requests_mock):
    """Immutable bodies and ordinary form data retain the original retry behavior."""
    from pyflumeng.constants import URL_OAUTH_TOKEN

    requests_mock.post(
        URL_OAUTH_TOKEN,
        json={"data": [dict(CONST_FLUME_TOKEN, refresh_token="rotated")]},
    )
    for body in (b"payload", "payload", {"value": "payload"}, [("value", "payload")]):
        auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
        sent = []

        def send(method, url, sent=sent, **kwargs):
            sent.append(kwargs["data"])
            response = Response()
            response.status_code = 401 if len(sent) == 1 else 200
            response._content = b'{"success":true}'
            return response

        session = Session()
        session.request = Mock(side_effect=send)
        assert FlumeClient(auth, http_session=session).request(
            "POST", "/upload", data=body
        )["success"]
        assert sent == [body, body]
        assert auth.token["refresh_token"] == "rotated"


def test_401_rewinds_seekable_request_streams(requests_mock):
    """Retry file streams from their original offset, including multipart files."""
    from io import BytesIO

    from pyflumeng.constants import URL_OAUTH_TOKEN

    requests_mock.post(
        URL_OAUTH_TOKEN,
        json={"data": [dict(CONST_FLUME_TOKEN, refresh_token="rotated")]},
    )
    for form in ("data", "form", "file", "file_tuple"):
        auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
        stream = BytesIO(b"prefixpayload")
        stream.seek(6)
        if form == "data":
            body = {"data": stream}
        elif form == "form":
            body = {"data": {"attachment": stream}}
        elif form == "file":
            body = {"files": {"attachment": stream}}
        else:
            body = {
                "files": {
                    "attachment": ("test.bin", stream, "application/octet-stream")
                }
            }
        sent = []

        def send(method, url, sent=sent, **kwargs):
            data = kwargs.get("data")
            if isinstance(data, dict):
                data = data["attachment"]
            if data is None:
                data = kwargs["files"]["attachment"]
                if isinstance(data, tuple):
                    data = data[1]
            sent.append(data.read())
            response = Response()
            response.status_code = 401 if len(sent) == 1 else 200
            response._content = b'{"success":true}'
            return response

        session = Session()
        session.request = Mock(side_effect=send)
        assert FlumeClient(auth, http_session=session).request(
            "POST", "/upload", **body
        )["success"]
        assert sent == [b"payload", b"payload"]
        assert auth.token["refresh_token"] == "rotated"


def test_non_replayable_stream_is_not_retried(requests_mock):
    """An exhausted one-shot body must not be silently resent empty."""
    from pyflumeng.constants import URL_OAUTH_TOKEN
    from pyflumeng.errors import FlumeHTTPError

    requests_mock.post(
        URL_OAUTH_TOKEN,
        json={"data": [dict(CONST_FLUME_TOKEN, refresh_token="rotated")]},
    )

    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    session = Session()
    sent = []

    def send(method, url, **kwargs):
        sent.append(list(kwargs["data"]))
        response = Response()
        response.status_code = 401
        response._content = b"Unauthorized"
        return response

    session.request = Mock(side_effect=send)
    with pytest.raises(FlumeHTTPError, match="replay"):
        FlumeClient(auth, http_session=session).request(
            "POST", "/upload", data=iter([b"payload"])
        )
    assert sent == [[b"payload"]]


def test_malformed_success_body_is_not_silently_accepted(requests_mock):
    from pyflumeng.constants import API_BASE_URL
    from pyflumeng.errors import FlumeResponseError

    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/{auth.user_id}"
    requests_mock.get(url, [{"text": "not-json"}, {"json": []}, {"status_code": 204}])
    client = FlumeClient(auth)
    with pytest.raises(FlumeResponseError):
        client.request("GET", f"/users/{auth.user_id}")
    with pytest.raises(FlumeResponseError):
        client.request("GET", f"/users/{auth.user_id}")
    assert client.request("GET", f"/users/{auth.user_id}") == {}


def test_multipart_401_retry_sends_full_payload(requests_mock):
    """The real requests encoder rebuilds a complete multipart body on retry."""
    from io import BytesIO

    from pyflumeng.constants import API_BASE_URL, URL_OAUTH_TOKEN

    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    endpoint = f"{API_BASE_URL}/users/{auth.user_id}/upload"
    requests_mock.post(endpoint, [{"status_code": 401}, {"json": {"success": True}}])
    requests_mock.post(
        URL_OAUTH_TOKEN,
        json={"data": [dict(CONST_FLUME_TOKEN, refresh_token="rotated")]},
    )
    stream = BytesIO(b"prefixpayload")
    stream.seek(6)

    result = FlumeClient(auth).request(
        "POST",
        f"/users/{auth.user_id}/upload",
        files={"attachment": ("test.bin", stream)},
    )

    assert result["success"] is True
    attempts = [
        request for request in requests_mock.request_history if request.url == endpoint
    ]
    assert len(attempts) == 2
    assert all(b"payload" in request.body for request in attempts)
    assert all(b"prefixpayload" not in request.body for request in attempts)


def test_401_does_not_replay_consumed_form_iterables(requests_mock):
    """An iterable nested in a form mapping must not be resent after exhaustion."""
    from pyflumeng.constants import URL_OAUTH_TOKEN
    from pyflumeng.errors import FlumeHTTPError

    requests_mock.post(
        URL_OAUTH_TOKEN,
        json={"data": [dict(CONST_FLUME_TOKEN, refresh_token="rotated")]},
    )
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    sent = []

    def send(method, url, **kwargs):
        sent.append(list(kwargs["data"]["values"]))
        response = Response()
        response.status_code = 401
        response._content = b"Unauthorized"
        return response

    session = Session()
    session.request = Mock(side_effect=send)
    with pytest.raises(FlumeHTTPError, match="replay"):
        FlumeClient(auth, http_session=session).request(
            "POST", "/upload", data={"values": iter(["first", "second"])}
        )

    assert sent == [["first", "second"]]
    assert auth.token["refresh_token"] == "rotated"


@pytest.mark.parametrize("failure", ["invalid_grant", "persist"])
def test_failed_401_refresh_restores_caller_stream(requests_mock, failure):
    """An authentication failure must not leave a replayable upload exhausted."""
    from io import BytesIO

    from pyflumeng.constants import URL_OAUTH_TOKEN
    from pyflumeng.errors import FlumeAuthError

    if failure == "invalid_grant":
        requests_mock.post(
            URL_OAUTH_TOKEN, status_code=400, json={"error": "invalid_grant"}
        )
        on_token_change = None
        error_type = FlumeAuthError
    else:
        requests_mock.post(
            URL_OAUTH_TOKEN,
            json={"data": [dict(CONST_FLUME_TOKEN, refresh_token="rotated")]},
        )

        def fail_to_save(token):
            raise OSError("Unable to save token")

        on_token_change = fail_to_save
        error_type = OSError

    auth = PersonalAuth(
        "user",
        "password",
        "id",
        "secret",
        CONST_FLUME_TOKEN,
        on_token_change=on_token_change,
    )
    stream = BytesIO(b"prefixpayload")
    stream.seek(6)
    session = Session()
    sent = []

    def send(method, url, **kwargs):
        sent.append(kwargs["data"].read())
        response = Response()
        response.status_code = 401
        response._content = b"Unauthorized"
        return response

    session.request = Mock(side_effect=send)
    with pytest.raises(error_type):
        FlumeClient(auth, http_session=session).request("POST", "/upload", data=stream)

    assert sent == [b"payload"]
    assert stream.tell() == 6
    assert stream.read() == b"payload"


def test_overlapping_quota_updates_publish_complete_snapshots():
    state = RateLimitState(120)
    paused, resume = Event(), Event()

    class SlowHeaders(dict):
        def get(self, key, default=None):
            if key == "Retry-After":
                paused.set()
                assert resume.wait(5)
            return super().get(key, default)

    throttled = SlowHeaders({"X-RateLimit-Remaining": "0", "Retry-After": "60"})
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(state.update_from_headers, throttled)
        try:
            assert paused.wait(5)
            state.update_from_headers({"X-RateLimit-Remaining": "119"})
            assert state.to_dict()["remaining"] == 119
        finally:
            resume.set()
        pending.result()
    snapshot = state.to_dict()
    assert (snapshot["remaining"], snapshot["retry_after"]) == (0, "60")
