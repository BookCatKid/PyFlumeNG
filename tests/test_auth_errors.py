"""Regression coverage for credential rejection and safe authentication logging."""

import logging
from urllib.parse import parse_qs

import pytest

from pyflumeng import FlumeAuth, FlumeAuthError, FlumePortalAuth, constants
from pyflumeng.utils import FlumeResponseError

from .constants import CONST_FLUME_TOKEN, CONST_TOKEN_FILE
from .utils import load_fixture


def test_personal_auth_does_not_log_secrets(requests_mock, caplog):
    """Never log request credentials or returned tokens, including on refresh."""
    caplog.set_level(logging.DEBUG, logger="pyflumeng.auth")
    requests_mock.post(constants.URL_OAUTH_TOKEN, text=load_fixture(CONST_TOKEN_FILE))
    auth = FlumeAuth(
        "example-user", "example-password", "example-client", "example-secret"
    )
    auth.refresh_token()
    assert len(requests_mock.request_history) == 2
    assert requests_mock.request_history[0].json()["password"] == "example-password"
    assert (
        requests_mock.request_history[1].json()["refresh_token"]
        == CONST_FLUME_TOKEN["refresh_token"]
    )
    for secret in (
        "example-user",
        "example-password",
        "example-client",
        "example-secret",
        CONST_FLUME_TOKEN["access_token"],
        CONST_FLUME_TOKEN["refresh_token"],
    ):
        assert secret not in caplog.text


@pytest.mark.parametrize(
    "status,body",
    [
        (401, {}),
        (403, {}),
        (400, {"error": "invalid_client"}),
        (400, {"error": "invalid_grant"}),
    ],
)
def test_personal_rejected_credentials(requests_mock, status, body):
    """Report credential rejection using the typed and legacy exception APIs."""
    requests_mock.post(constants.URL_OAUTH_TOKEN, status_code=status, json=body)
    with pytest.raises(FlumeAuthError) as exc:
        FlumeAuth("user", "password", "client", "secret")
    assert isinstance(exc.value, FlumeResponseError)


@pytest.mark.parametrize(
    "status,body",
    [
        (400, {"error": "invalid_request"}),
        (400, {"error": ["invalid_client"]}),
        (429, {}),
        (503, {}),
    ],
)
def test_personal_other_failures(requests_mock, status, body):
    """Do not ask users to replace credentials for unrelated failures."""
    requests_mock.post(constants.URL_OAUTH_TOKEN, status_code=status, json=body)
    with pytest.raises(FlumeResponseError) as exc:
        FlumeAuth("user", "password", "client", "secret")
    assert not isinstance(exc.value, FlumeAuthError)


@pytest.mark.parametrize("status", [401, 403, 503])
def test_portal_authorize_http_error(requests_mock, status):
    """Classify HTTP rejection even when the server responds with HTML."""
    requests_mock.get(constants.PORTAL_API_URL + "/account/login", text="<form />")
    requests_mock.post(
        constants.PORTAL_OAUTH_AUTHORIZE_URL, status_code=status, text="<html />"
    )
    with pytest.raises(FlumeResponseError) as exc:
        FlumePortalAuth("user", "password")
    assert isinstance(exc.value, FlumeAuthError) == (status in (401, 403))


@pytest.mark.parametrize("valid_state", [True, False])
def test_portal_authorize_oauth_error(requests_mock, valid_state):
    """Only trust the OAuth rejection when the response state matches."""
    requests_mock.get(constants.PORTAL_API_URL + "/account/login", text="<form />")

    def authorize(request, context):
        state = parse_qs(request.text)["state"][0] if valid_state else "unrelated"
        context.status_code = 302
        context.headers["Location"] = "{0}?error=access_denied&state={1}".format(
            constants.PORTAL_REDIRECT_URI, state
        )
        return ""

    requests_mock.post(constants.PORTAL_OAUTH_AUTHORIZE_URL, text=authorize)
    with pytest.raises(FlumeResponseError) as exc:
        FlumePortalAuth("user", "password")
    assert isinstance(exc.value, FlumeAuthError) == valid_state
