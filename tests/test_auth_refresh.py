"""Token refresh and legacy request behavior."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier, Event
from urllib.parse import parse_qs

import jwt
import pytest

from pyflumeng import (
    FlumeAuth,
    FlumeData,
    FlumeDeviceList,
    FlumeLeakList,
    FlumeNotificationList,
    FlumePortalAuth,
    FlumeUsageAlertList,
)
from pyflumeng.constants import (
    API_BASE_URL,
    PORTAL_API_URL,
    PORTAL_OAUTH_AUTHORIZE_URL,
    PORTAL_OAUTH_TOKEN_URL,
    PORTAL_REDIRECT_URI,
    URL_OAUTH_TOKEN,
)
from pyflumeng.errors import FlumeAuthError, FlumeResponseError

from .constants import CONST_FLUME_TOKEN


def personal_auth():
    return FlumeAuth("user", "password", "client", "secret", CONST_FLUME_TOKEN)


@pytest.mark.parametrize("portal", [False, True])
def test_retrieve_token_serializes_authentication(requests_mock, portal):
    """A concurrent refresh uses the credentials returned by retrieval."""
    auth = (
        FlumePortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
        if portal
        else personal_auth()
    )
    retrieving = Event()
    release = Event()
    refresh_started = Event()
    refresh_sent = Event()

    def reply(request, context):
        content_type = request.headers.get("Content-Type", "")
        params = (
            request.json()
            if content_type.startswith("application/json")
            else {key: value[0] for key, value in parse_qs(request.text).items()}
        )
        if params["grant_type"] == "refresh_token":
            refresh_sent.set()
            assert params["refresh_token"] == "retrieved"
            return {"data": [dict(CONST_FLUME_TOKEN, refresh_token="rotated")]}
        retrieving.set()
        assert release.wait(5)
        return {"data": [dict(CONST_FLUME_TOKEN, refresh_token="retrieved")]}

    if portal:
        requests_mock.get(PORTAL_API_URL + "/account/login", text="<form />")

        def authorize(request, context):
            state = parse_qs(request.text)["state"][0]
            context.status_code = 302
            context.headers["Location"] = (
                f"{PORTAL_REDIRECT_URI}?code=login-code&state={state}"
            )
            return ""

        requests_mock.post(PORTAL_OAUTH_AUTHORIZE_URL, text=authorize)
        requests_mock.post(PORTAL_OAUTH_TOKEN_URL, json=reply)
    else:
        requests_mock.post(URL_OAUTH_TOKEN, json=reply)

    def refresh():
        refresh_started.set()
        auth.refresh_token()

    with ThreadPoolExecutor(max_workers=2) as executor:
        retrieval = executor.submit(auth.retrieve_token)
        assert retrieving.wait(5)
        refreshed = executor.submit(refresh)
        try:
            assert refresh_started.wait(5)
            assert not refresh_sent.wait(0.1)
        finally:
            release.set()
        retrieval.result(timeout=5)
        refreshed.result(timeout=5)

    assert refresh_sent.is_set()
    assert auth.token is not None
    assert auth.token["refresh_token"] == "rotated"


def test_portal_logout_waits_for_refresh(requests_mock):
    """Logout revokes the newest refresh token and does not restore auth."""
    auth = FlumePortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
    refreshing = Event()
    release = Event()
    logout_started = Event()
    logout_sent = Event()

    def refresh_reply(request, context):
        refreshing.set()
        assert release.wait(5)
        return {"data": [dict(CONST_FLUME_TOKEN, refresh_token="rotated")]}

    def logout_reply(request, context):
        logout_sent.set()
        assert request.json()["refresh_token"] == "rotated"
        return {"success": True}

    requests_mock.post(PORTAL_OAUTH_TOKEN_URL, json=refresh_reply)
    requests_mock.post(PORTAL_API_URL + "/oauth/logout", json=logout_reply)

    def logout():
        logout_started.set()
        return auth.logout()

    with ThreadPoolExecutor(max_workers=2) as executor:
        refreshed = executor.submit(auth.refresh_token)
        assert refreshing.wait(5)
        logged_out = executor.submit(logout)
        try:
            assert logout_started.wait(5)
            assert not logout_sent.wait(0.1)
        finally:
            release.set()
        refreshed.result(timeout=5)
        assert logged_out.result(timeout=5) == {"success": True}

    assert logout_sent.is_set()
    assert auth.token is None
    assert auth.authorization_header is None
    for method in (auth.ensure_valid, auth.refresh_token):
        with pytest.raises(FlumeResponseError, match="not authenticated"):
            method()
    assert requests_mock.call_count == 2


@pytest.mark.parametrize(
    "operation",
    ("data", "devices", "leaks", "notifications", "usage", "usage_patch"),
)
def test_legacy_requests_refresh_expired_tokens(requests_mock, operation):
    """Every legacy HTTP request sends the newly refreshed access token."""
    auth = personal_auth()
    fresh_access = jwt.encode(
        {
            "user_id": "user_id",
            "exp": int((datetime.now(timezone.utc) + timedelta(hours=4)).timestamp()),
        },
        "test-key-long-enough-for-hmac-sha256",
        algorithm="HS256",
    )
    fresh_token = dict(CONST_FLUME_TOKEN)
    fresh_token["access_token"] = fresh_access
    fresh_token["refresh_token"] = "rotated"
    requests_mock.post(URL_OAUTH_TOKEN, json={"data": [fresh_token]})

    user_url = f"{API_BASE_URL}/users/user_id"
    method, url, response = {
        "data": (
            "POST",
            f"{user_url}/devices/meter/query",
            {"data": [{"sample": [{"value": 2}]}]},
        ),
        "devices": ("GET", f"{user_url}/devices", {"data": []}),
        "leaks": ("GET", f"{user_url}/devices/meter/leaks/active", {"data": []}),
        "notifications": ("GET", f"{user_url}/notifications", {"data": []}),
        "usage": ("GET", f"{user_url}/usage-alerts", {"data": []}),
        "usage_patch": (
            "PATCH",
            f"{user_url}/devices/meter/rules/usage-alerts/rule",
            {"data": []},
        ),
    }[operation]
    requests_mock.register_uri(method, url, json=response)

    if operation == "usage_patch":
        requests_mock.get(f"{user_url}/usage-alerts", json={"data": []})
        usage = FlumeUsageAlertList(auth)

    assert auth._decoded_token is not None
    auth._decoded_token["exp"] = 0

    if operation == "data":
        data = FlumeData(
            auth,
            "meter",
            "UTC",
            query_payload={"queries": [{"request_id": "sample"}]},
            update_on_init=False,
        )
        data.update_force()
        assert data.values["sample"] == 2
    elif operation == "devices":
        FlumeDeviceList(auth)
    elif operation == "leaks":
        FlumeLeakList(auth, "meter")
    elif operation == "notifications":
        FlumeNotificationList(auth)
    elif operation == "usage":
        FlumeUsageAlertList(auth)
    else:
        usage.update_usage_alert_rule("meter", "rule", {"active": False})

    refresh_request, api_request = requests_mock.request_history[-2:]
    assert refresh_request.url == URL_OAUTH_TOKEN
    assert refresh_request.json()["grant_type"] == "refresh_token"
    assert api_request.method == method
    assert api_request.headers["authorization"] == f"Bearer {fresh_access}"


@pytest.mark.parametrize("portal", [False, True])
@pytest.mark.parametrize(
    "error_body", [{"message": "Invalid Grant"}, {"error": "invalid_grant"}]
)
def test_invalid_refresh_token_requires_reauthentication(
    requests_mock, portal, error_body
):
    """An invalid refresh grant is an auth failure, including Flume's envelope."""
    auth = (
        FlumePortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
        if portal
        else personal_auth()
    )
    token_url = PORTAL_OAUTH_TOKEN_URL if portal else URL_OAUTH_TOKEN
    requests_mock.post(
        token_url, status_code=400, json={"success": False, **error_body}
    )

    with pytest.raises(FlumeAuthError):
        auth.refresh_token()


@pytest.mark.parametrize("portal", [False, True])
def test_non_authentication_token_error_remains_response_error(requests_mock, portal):
    """Unrelated bad token responses should not trigger reauthentication."""
    auth = (
        FlumePortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
        if portal
        else personal_auth()
    )
    token_url = PORTAL_OAUTH_TOKEN_URL if portal else URL_OAUTH_TOKEN
    requests_mock.post(
        token_url, status_code=400, json={"message": "Request is malformed"}
    )

    with pytest.raises(FlumeResponseError) as error:
        auth.refresh_token()
    assert not isinstance(error.value, FlumeAuthError)


def test_portal_access_only_session_renews_from_credentials(requests_mock):
    """An expiring access-only Portal session can obtain a fresh token."""
    access_only = {k: v for k, v in CONST_FLUME_TOKEN.items() if k != "refresh_token"}
    full = dict(CONST_FLUME_TOKEN, refresh_token="recovered")
    auth = FlumePortalAuth("user", "password", flume_token=access_only)
    assert auth._decoded_token is not None
    auth._decoded_token["exp"] = 0
    requests_mock.get(PORTAL_API_URL + "/account/login", text="<form />")

    def authorize(request, context):
        state = parse_qs(request.text)["state"][0]
        context.status_code = 302
        context.headers["Location"] = (
            f"{PORTAL_REDIRECT_URI}?code=login-code&state={state}"
        )
        return ""

    requests_mock.post(PORTAL_OAUTH_AUTHORIZE_URL, text=authorize)
    requests_mock.post(PORTAL_OAUTH_TOKEN_URL, json={"data": [full]})

    auth.ensure_valid()

    assert auth.token == full
    assert [request.method for request in requests_mock.request_history] == [
        "GET",
        "POST",
        "POST",
    ]


def test_portal_logout_renews_expired_access_before_revocation(requests_mock):
    """Revoke the currently rotated refresh token with a valid bearer."""
    auth = FlumePortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
    assert auth._decoded_token is not None
    auth._decoded_token["exp"] = 0
    rotated = dict(CONST_FLUME_TOKEN, refresh_token="rotated")
    requests_mock.post(PORTAL_OAUTH_TOKEN_URL, json={"data": [rotated]})

    def revoke(request, context):
        assert request.json() == {"refresh_token": "rotated"}
        assert request.headers["authorization"] == f"Bearer {rotated['access_token']}"
        return {"success": True}

    requests_mock.post(PORTAL_API_URL + "/oauth/logout", json=revoke)

    assert auth.logout() == {"success": True}
    assert auth.token is None
    assert [request.url for request in requests_mock.request_history] == [
        PORTAL_OAUTH_TOKEN_URL,
        PORTAL_API_URL + "/oauth/logout",
    ]


def test_portal_refresh_without_new_refresh_token_keeps_previous(requests_mock):
    """OAuth refresh responses may omit the unchanged refresh token."""
    auth = FlumePortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
    response = {"data": [{"access_token": CONST_FLUME_TOKEN["access_token"]}]}
    requests_mock.post(PORTAL_OAUTH_TOKEN_URL, json=response)

    auth.refresh_token()

    assert auth.token is not None
    assert auth.token["refresh_token"] == CONST_FLUME_TOKEN["refresh_token"]


def test_failed_logout_keeps_token_for_retry(requests_mock):
    """Failed revocation must leave credentials available to retry."""
    auth = FlumePortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
    requests_mock.post(
        PORTAL_API_URL + "/oauth/logout",
        [
            {"status_code": 500, "text": "Unavailable"},
            {"json": {"success": True}},
        ],
    )
    with pytest.raises(FlumeResponseError):
        auth.logout()
    assert auth.token == CONST_FLUME_TOKEN
    assert auth.authorization_header is not None

    assert auth.logout() == {"success": True}
    assert auth.token is None


def test_invalid_grant_in_message_overrides_unrelated_error(requests_mock):
    """Flume may return both a generic error and an invalid grant message."""
    auth = personal_auth()
    requests_mock.post(
        URL_OAUTH_TOKEN,
        status_code=400,
        json={"success": False, "error": "bad_request", "message": "Invalid Grant"},
    )
    with pytest.raises(FlumeAuthError):
        auth.refresh_token()


def test_personal_token_change_callback_on_login_and_refresh(requests_mock):
    """Notify about newly obtained tokens, including initial password login."""
    retrieved = dict(CONST_FLUME_TOKEN, refresh_token="retrieved")
    rotated = dict(CONST_FLUME_TOKEN, refresh_token="rotated")
    changes = []

    def reply(request, context):
        grant = request.json()["grant_type"]
        if grant == "password":
            return {"data": [retrieved]}
        assert grant == "refresh_token"
        return {"data": [rotated]}

    requests_mock.post(URL_OAUTH_TOKEN, json=reply)
    auth = FlumeAuth(
        "user", "password", "client", "secret", on_token_change=changes.append
    )
    assert changes == [retrieved]

    auth.refresh_token()
    assert changes == [retrieved, rotated]
    auth.refresh_token()
    assert changes == [retrieved, rotated]


def test_personal_token_change_callback_ignores_restored_token(requests_mock):
    """Loading an existing token does not trigger a persistence callback."""
    changes = []
    auth = FlumeAuth(
        "user",
        "password",
        "client",
        "secret",
        flume_token=CONST_FLUME_TOKEN,
        on_token_change=changes.append,
    )
    assert changes == []

    rotated = dict(CONST_FLUME_TOKEN, refresh_token="rotated")
    requests_mock.post(URL_OAUTH_TOKEN, json={"data": [rotated]})
    auth.refresh_token()
    assert changes == [rotated]


def test_personal_token_change_callback_on_concurrent_validation(requests_mock):
    """Concurrent token checks notify exactly once for a single refresh."""
    changes = []
    token = dict(CONST_FLUME_TOKEN, refresh_token="rotated")
    workers_ready = Barrier(2)
    refresh_started = Event()
    release_refresh = Event()

    def reply(request, context):
        refresh_started.set()
        assert release_refresh.wait(5)
        return {"data": [token]}

    requests_mock.post(URL_OAUTH_TOKEN, json=reply)
    auth = FlumeAuth(
        "user",
        "password",
        "client",
        "secret",
        flume_token=CONST_FLUME_TOKEN,
        on_token_change=changes.append,
    )
    assert auth._decoded_token is not None
    auth._decoded_token["exp"] = 0

    def validate():
        workers_ready.wait(timeout=5)
        auth.ensure_valid()

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(validate) for _ in range(2)]
        try:
            assert refresh_started.wait(5)
        finally:
            release_refresh.set()
        for future in futures:
            future.result(timeout=5)

    assert requests_mock.call_count == 1
    assert changes == [token]


def test_personal_token_change_callback_retries_failed_persistence(requests_mock):
    """Retry persisting the rotated token before another network request."""
    rotated = dict(CONST_FLUME_TOKEN, refresh_token="rotated")
    requests_mock.post(URL_OAUTH_TOKEN, json={"data": [rotated]})
    attempts = []

    def persist(token):
        attempts.append(token)
        if len(attempts) == 1:
            raise OSError("Cannot write token")

    auth = FlumeAuth(
        "user",
        "password",
        "client",
        "secret",
        flume_token=CONST_FLUME_TOKEN,
        on_token_change=persist,
    )
    with pytest.raises(OSError, match="Cannot write token"):
        auth.refresh_token()

    assert auth.token == rotated
    assert len(requests_mock.request_history) == 1

    auth.ensure_valid()
    auth.ensure_valid()

    assert attempts == [rotated, rotated]
    assert len(requests_mock.request_history) == 1


def test_personal_token_change_callback_fallback_notifies_once(requests_mock):
    """Fallback password login reports the final token only once."""
    recovered = dict(CONST_FLUME_TOKEN, refresh_token="recovered")
    changes = []

    def reply(request, context):
        grant = request.json()["grant_type"]
        if grant == "refresh_token":
            return {"data": [{"access_token": "malformed-jwt", "refresh_token": "bad"}]}
        assert grant == "password"
        return {"data": [recovered]}

    requests_mock.post(URL_OAUTH_TOKEN, json=reply)
    auth = FlumeAuth(
        "user",
        "password",
        "client",
        "secret",
        flume_token=CONST_FLUME_TOKEN,
        on_token_change=changes.append,
    )
    auth.refresh_token()

    assert auth.token == recovered
    assert changes == [recovered]
    assert len(requests_mock.request_history) == 2


def test_personal_token_change_callback_can_reenter_validation(requests_mock):
    """A callback may safely validate the same auth instance."""
    rotated = dict(CONST_FLUME_TOKEN, refresh_token="rotated")
    requests_mock.post(URL_OAUTH_TOKEN, json={"data": [rotated]})
    callbacks = []

    def persist(token):
        callbacks.append(token)
        auth.ensure_valid()

    auth = FlumeAuth(
        "user",
        "password",
        "client",
        "secret",
        flume_token=CONST_FLUME_TOKEN,
        on_token_change=persist,
    )
    auth.refresh_token()

    assert callbacks == [rotated]
    assert requests_mock.call_count == 1


def test_personal_token_change_callback_ignores_unchanged_fallback(requests_mock):
    """An invalid refresh followed by an unchanged password token needs no save."""
    changes = []

    def reply(request, context):
        grant = request.json()["grant_type"]
        if grant == "refresh_token":
            return {"data": [{"access_token": "malformed-jwt", "refresh_token": "bad"}]}
        assert grant == "password"
        return {"data": [dict(CONST_FLUME_TOKEN)]}

    requests_mock.post(URL_OAUTH_TOKEN, json=reply)
    auth = FlumeAuth(
        "user",
        "password",
        "client",
        "secret",
        flume_token=CONST_FLUME_TOKEN,
        on_token_change=changes.append,
    )
    auth.refresh_token()

    assert auth.token == CONST_FLUME_TOKEN
    assert changes == []
    assert requests_mock.call_count == 2


def test_personal_callback_saves_token_rotated_during_callback(requests_mock):
    """Nested refreshes must persist the most recently rotated token."""
    first = dict(CONST_FLUME_TOKEN, refresh_token="first")
    second = dict(CONST_FLUME_TOKEN, refresh_token="second")
    requests_mock.post(
        URL_OAUTH_TOKEN,
        [{"json": {"data": [first]}}, {"json": {"data": [second]}}],
    )
    changes = []

    def persist(token):
        changes.append(token)
        if len(changes) == 1:
            auth.refresh_token()

    auth = FlumeAuth(
        "user",
        "password",
        "client",
        "secret",
        flume_token=CONST_FLUME_TOKEN,
        on_token_change=persist,
    )
    auth.refresh_token()

    assert auth.token == second
    assert changes == [first, second]
    assert requests_mock.call_count == 2
