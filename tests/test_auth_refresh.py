"""Token refresh and legacy request behavior."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier, Event
from urllib.parse import parse_qs

import jwt
import pytest

from pyflumeng import FlumeClient, PersonalAuth, PortalAuth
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
    return PersonalAuth("user", "password", "client", "secret", CONST_FLUME_TOKEN)


@pytest.mark.parametrize("portal", [False, True])
def test_retrieve_token_serializes_authentication(requests_mock, portal):
    """A concurrent refresh uses the credentials returned by retrieval."""
    auth = (
        PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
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
    auth = PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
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
    ("data", "devices", "leaks", "notifications", "usage"),
)
def test_client_requests_refresh_expired_tokens(requests_mock, operation):
    """Every client HTTP request sends the newly refreshed access token."""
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
    }[operation]
    requests_mock.register_uri(method, url, json=response)

    assert auth._decoded_token is not None
    auth._decoded_token["exp"] = 0

    if operation == "data":
        results = FlumeClient(auth).query(
            "meter", {"queries": [{"request_id": "sample"}]}
        )
        assert results[0]["sample"][0]["value"] == 2
    elif operation == "devices":
        FlumeClient(auth).list_devices()
    elif operation == "leaks":
        FlumeClient(auth).list_leaks("meter")
    elif operation == "notifications":
        FlumeClient(auth).list_notifications()
    else:
        FlumeClient(auth).list_usage_alerts()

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
        PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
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
        PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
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


@pytest.mark.parametrize(
    "rejection", [None, {"message": "Invalid Grant"}, {"error": "invalid_grant"}]
)
def test_portal_session_renews_from_credentials(requests_mock, rejection):
    """Missing and explicitly rejected refresh grants can use one fresh login."""
    access_only = {k: v for k, v in CONST_FLUME_TOKEN.items() if k != "refresh_token"}
    full = dict(CONST_FLUME_TOKEN, refresh_token="recovered")
    changes = []
    auth = PortalAuth(
        "user",
        "password",
        flume_token=CONST_FLUME_TOKEN if rejection else access_only,
        recover_invalid_grant=True,
        on_token_change=changes.append,
    )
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
    responses = [{"json": {"data": [full]}}]
    if rejection:
        responses.insert(0, {"status_code": 400, "json": rejection})
    requests_mock.post(PORTAL_OAUTH_TOKEN_URL, responses)

    auth.ensure_valid()

    assert auth.token == full
    assert changes == [full]
    assert [request.method for request in requests_mock.request_history] == (
        ["POST"] if rejection else []
    ) + [
        "GET",
        "POST",
        "POST",
    ]


def test_portal_logout_renews_expired_access_before_revocation(requests_mock):
    """Revoke the currently rotated refresh token with a valid bearer."""
    auth = PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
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


def test_logout_rotation_skips_persistence_until_revocation_fails(requests_mock):
    saved = []
    rotated = dict(CONST_FLUME_TOKEN, refresh_token="rotated")

    def persist(token):
        saved.append(token)
        raise OSError("storage unavailable")

    auth = PortalAuth(
        "user", "password", flume_token=CONST_FLUME_TOKEN, on_token_change=persist
    )
    auth._decoded_token["exp"] = 0
    requests_mock.post(PORTAL_OAUTH_TOKEN_URL, json={"data": [rotated]})
    requests_mock.post(PORTAL_API_URL + "/oauth/logout", json={"success": True})
    assert auth.logout() == {"success": True}
    assert requests_mock.last_request.json() == {"refresh_token": "rotated"}
    assert saved == []
    assert auth.token is None


def test_failed_revocation_persists_logout_rotation(requests_mock):
    saved = []
    rotated = dict(CONST_FLUME_TOKEN, refresh_token="rotated")
    auth = PortalAuth(
        "user", "password", flume_token=CONST_FLUME_TOKEN, on_token_change=saved.append
    )
    auth._decoded_token["exp"] = 0
    requests_mock.post(PORTAL_OAUTH_TOKEN_URL, json={"data": [rotated]})
    requests_mock.post(PORTAL_API_URL + "/oauth/logout", status_code=500)
    with pytest.raises(FlumeResponseError):
        auth.logout()
    assert saved == [rotated]
    assert auth.token == rotated
    auth.ensure_valid()
    assert saved == [rotated]


def test_failed_logout_retries_pending_persistence_without_rotating(requests_mock):
    """Retry saving the same token when storage recovers but revocation still fails."""
    attempts = []
    rotated = dict(CONST_FLUME_TOKEN, refresh_token="rotated")

    def persist(token):
        attempts.append(token)
        if len(attempts) == 1:
            raise OSError("storage failure")

    auth = PortalAuth(
        "user", "password", flume_token=CONST_FLUME_TOKEN, on_token_change=persist
    )
    auth._decoded_token["exp"] = 0
    refresh = requests_mock.post(PORTAL_OAUTH_TOKEN_URL, json={"data": [rotated]})
    revoke = requests_mock.post(PORTAL_API_URL + "/oauth/logout", status_code=500)

    with pytest.raises(OSError, match="storage failure"):
        auth.logout()
    with pytest.raises(FlumeResponseError):
        auth.logout()

    assert refresh.call_count == 1
    assert revoke.call_count == 2
    assert attempts == [rotated, rotated]
    assert auth._pending_token_change is None


def test_portal_refresh_without_new_refresh_token_keeps_previous(requests_mock):
    """OAuth refresh responses may omit the unchanged refresh token."""
    auth = PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
    response = {"data": [{"access_token": CONST_FLUME_TOKEN["access_token"]}]}
    requests_mock.post(PORTAL_OAUTH_TOKEN_URL, json=response)

    auth.refresh_token()

    assert auth.token is not None
    assert auth.token["refresh_token"] == CONST_FLUME_TOKEN["refresh_token"]


def test_failed_logout_keeps_token_for_retry(requests_mock):
    """Failed revocation must leave credentials available to retry."""
    auth = PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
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


def test_portal_invalid_refresh_claims_preserve_current_session(requests_mock):
    """A failed token refresh must not overwrite a valid authenticated session."""
    changed = []
    auth = PortalAuth(
        "user",
        "password",
        flume_token=CONST_FLUME_TOKEN,
        on_token_change=changed.append,
    )
    old_token = auth.token.copy()
    old_header = auth.authorization_header.copy()
    malformed = jwt.encode(
        {"user_id": "user_id"},
        "test-key-for-bad-token-validation-123",
        algorithm="HS256",
    )
    requests_mock.post(
        PORTAL_OAUTH_TOKEN_URL,
        json={"data": [{"access_token": malformed, "refresh_token": "new"}]},
    )

    with pytest.raises(FlumeResponseError, match="invalid JWT claims"):
        auth.refresh_token()

    assert auth.token == old_token
    assert auth.authorization_header == old_header
    assert auth.user_id == "user_id"
    assert changed == []
    auth.ensure_valid()


@pytest.mark.parametrize("expiry", [1e20, 9999999999999, float("inf")])
def test_portal_invalid_expiration_does_not_replace_persisted_token(
    requests_mock, expiry
):
    changed = []
    auth = PortalAuth(
        "user",
        "password",
        flume_token=CONST_FLUME_TOKEN,
        on_token_change=changed.append,
    )
    original = auth.token
    original_header = auth.authorization_header
    invalid = jwt.encode(
        {"user_id": "user_id", "exp": expiry},
        "test-key-long-enough-for-hmac-sha256",
        algorithm="HS256",
    )
    requests_mock.post(
        PORTAL_OAUTH_TOKEN_URL,
        json={"data": [{"access_token": invalid, "refresh_token": "unusable"}]},
    )

    with pytest.raises(FlumeResponseError, match="invalid JWT claims"):
        auth.refresh_token()

    assert auth.token == original
    assert auth.authorization_header == original_header
    assert changed == []
    auth.ensure_valid()
    with pytest.raises(FlumeResponseError, match="invalid JWT claims"):
        PortalAuth("user", "password", flume_token={"access_token": invalid})


def test_portal_logout_discards_failed_token_persistence(requests_mock):
    """Revoked refresh tokens must not be persisted by future auth calls."""
    changed = []
    rotated = dict(CONST_FLUME_TOKEN, refresh_token="rotated")

    def persist(token):
        changed.append(token)
        raise OSError("storage failure")

    requests_mock.post(PORTAL_OAUTH_TOKEN_URL, json={"data": [rotated]})
    requests_mock.post(
        PORTAL_API_URL + "/oauth/logout",
        [{"status_code": 500, "json": {"success": False}}, {"json": {"success": True}}],
    )
    auth = PortalAuth(
        "user",
        "password",
        flume_token=CONST_FLUME_TOKEN,
        on_token_change=persist,
    )
    with pytest.raises(OSError, match="storage failure"):
        auth.refresh_token()
    assert changed == [rotated]

    with pytest.raises(OSError, match="storage failure"):
        auth.logout()
    assert changed == [rotated, rotated]
    assert auth._pending_token_change == rotated
    assert auth.logout() == {"success": True}
    assert auth.token is None
    with pytest.raises(FlumeResponseError, match="not authenticated"):
        auth.ensure_valid()
    assert changed == [rotated, rotated]
    assert auth._pending_token_change is None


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
    auth = PersonalAuth(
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
    auth = PersonalAuth(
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
    auth = PersonalAuth(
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

    auth = PersonalAuth(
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
    auth = PersonalAuth(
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
    auth = PersonalAuth(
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


@pytest.mark.parametrize(
    "status,code",
    [
        (400, "invalid_client"),
        (400, "access_denied"),
        (401, "invalid_grant"),
        (503, "invalid_grant"),
    ],
)
def test_portal_recovery_is_specific_to_rejected_refresh(requests_mock, status, code):
    """Other responses must not cause a password login."""
    auth = PortalAuth("user", "password", CONST_FLUME_TOKEN, recover_invalid_grant=True)
    requests_mock.post(PORTAL_OAUTH_TOKEN_URL, status_code=status, json={"error": code})
    with pytest.raises((FlumeAuthError, FlumeResponseError)):
        auth.refresh_token()
    assert requests_mock.call_count == 1


def test_rejected_recovery_login_does_not_loop(requests_mock):
    """A second invalid grant during code exchange must reach the caller."""
    auth = PortalAuth("user", "password", CONST_FLUME_TOKEN, recover_invalid_grant=True)
    requests_mock.post(
        PORTAL_OAUTH_TOKEN_URL, status_code=400, json={"message": "Invalid Grant"}
    )
    requests_mock.get(PORTAL_API_URL + "/account/login", text="<form />")

    def authorize(request, context):
        state = parse_qs(request.text)["state"][0]
        context.status_code = 302
        context.headers["Location"] = (
            f"{PORTAL_REDIRECT_URI}?code=login-code&state={state}"
        )
        return ""

    login = requests_mock.post(PORTAL_OAUTH_AUTHORIZE_URL, text=authorize)
    with pytest.raises(FlumeAuthError):
        auth.refresh_token()
    assert login.call_count == 1
    assert auth.token == CONST_FLUME_TOKEN


@pytest.mark.parametrize(
    "cached",
    [
        {},
        {"access_token": 42},
        dict(CONST_FLUME_TOKEN, refresh_token=None),
        dict(CONST_FLUME_TOKEN, refresh_token=42),
    ],
)
def test_personal_invalid_cache_signs_in_once(requests_mock, cached):
    """Invalid saved fields follow the same login path as invalid claims."""
    changes = []
    login = requests_mock.post(
        URL_OAUTH_TOKEN, json={"data": [dict(CONST_FLUME_TOKEN)]}
    )

    auth = PersonalAuth(
        "user", "password", "id", "secret", cached, on_token_change=changes.append
    )
    auth.ensure_valid()

    assert login.call_count == 1
    assert login.last_request.json()["grant_type"] == "password"
    assert auth.token == CONST_FLUME_TOKEN
    assert changes == [CONST_FLUME_TOKEN]


def test_personal_invalid_cache_bad_login_response(requests_mock):
    """A malformed server response must not trigger another login or be saved."""
    changes = []
    invalid = dict(CONST_FLUME_TOKEN, refresh_token=None)
    login = requests_mock.post(URL_OAUTH_TOKEN, json={"data": [invalid]})

    with pytest.raises(FlumeResponseError, match="refresh_token"):
        PersonalAuth(
            "user", "password", "id", "secret", invalid, on_token_change=changes.append
        )

    assert login.call_count == 1
    assert not changes


@pytest.mark.parametrize("refresh_token", ["", "rejected"])
def test_personal_refresh_recovery(requests_mock, refresh_token):
    saved = []
    auth = PersonalAuth(
        "user",
        "password",
        "client",
        "secret",
        flume_token=dict(CONST_FLUME_TOKEN, refresh_token=refresh_token),
        on_token_change=saved.append,
        recover_invalid_grant=True,
    )
    replies = [{"json": {"data": [dict(CONST_FLUME_TOKEN)]}}]
    if refresh_token:
        replies.insert(0, {"status_code": 400, "json": {"message": "Invalid Grant"}})
    login = requests_mock.post(URL_OAUTH_TOKEN, replies)
    auth.refresh_token()
    grants = [r.json()["grant_type"] for r in login.request_history]
    assert grants == (["refresh_token", "password"] if refresh_token else ["password"])
    assert saved == [CONST_FLUME_TOKEN]


@pytest.mark.parametrize("error", ["invalid_client", "invalid_grant"])
def test_personal_refresh_recovery_stops(requests_mock, error):
    auth = PersonalAuth(
        "user",
        "password",
        "client",
        "secret",
        flume_token=CONST_FLUME_TOKEN,
        recover_invalid_grant=True,
    )
    login = requests_mock.post(URL_OAUTH_TOKEN, status_code=400, json={"error": error})
    with pytest.raises(FlumeAuthError):
        auth.refresh_token()
    assert login.call_count == (2 if error == "invalid_grant" else 1)


def test_personal_bad_refresh_claims_login_rejected(requests_mock):
    auth = PersonalAuth(
        "user",
        "password",
        "client",
        "secret",
        flume_token=CONST_FLUME_TOKEN,
        recover_invalid_grant=True,
    )
    login = requests_mock.post(
        URL_OAUTH_TOKEN,
        [
            {"json": {"data": [{"access_token": "bad"}]}},
            {"status_code": 400, "json": {"error": "invalid_grant"}},
        ],
    )
    with pytest.raises(FlumeAuthError):
        auth.refresh_token()
    assert login.call_count == 2


def test_personal_recovery_preserves_account(requests_mock):
    """Do not replay a request or save a token belonging to another account."""
    saved = []
    auth = PersonalAuth(
        "user",
        "password",
        "client",
        "secret",
        flume_token=CONST_FLUME_TOKEN,
        recover_invalid_grant=True,
        on_token_change=saved.append,
    )
    original_header = auth.authorization_header.copy()
    other = jwt.encode(
        {"user_id": "other", "exp": int(datetime.now(timezone.utc).timestamp()) + 3600},
        "test-key-long-enough-for-hmac-sha256",
        algorithm="HS256",
    )
    devices = requests_mock.get(
        API_BASE_URL + "/users/user_id/devices", status_code=401
    )
    requests_mock.post(
        URL_OAUTH_TOKEN,
        [
            {"status_code": 400, "json": {"error": "invalid_grant"}},
            {"json": {"data": [{"access_token": other}]}},
        ],
    )
    with pytest.raises(FlumeAuthError, match="different account"):
        FlumeClient(auth).list_devices()
    assert devices.call_count == 1
    assert auth.user_id == "user_id"
    assert auth.token == CONST_FLUME_TOKEN
    assert auth.authorization_header == original_header
    assert not saved
