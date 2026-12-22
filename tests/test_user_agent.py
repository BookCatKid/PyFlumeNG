"""Verify all Flume transports identify the installed PyFlumeNG release."""

from urllib.parse import parse_qs

from requests import Session

from pyflumeng import FlumeClient, PersonalAuth, PortalAuth
from pyflumeng._version import __version__
from pyflumeng.constants import (
    API_BASE_URL,
    PORTAL_API_URL,
    PORTAL_OAUTH_AUTHORIZE_URL,
    PORTAL_OAUTH_TOKEN_URL,
    PORTAL_REDIRECT_URI,
    URL_OAUTH_TOKEN,
)

from .constants import CONST_FLUME_TOKEN


def test_personal_user_agent_on_login_refresh_and_api_retry(requests_mock):
    """Every personal API request includes the version, even with a 401 retry."""
    session = Session()
    session.headers["User-Agent"] = "ExampleApp/2"
    expected = f"PyFlumeNG/{__version__} ExampleApp/2"
    requests_mock.post(URL_OAUTH_TOKEN, json={"data": [dict(CONST_FLUME_TOKEN)]})
    auth = PersonalAuth("u", "p", "client", "secret", http_session=session)
    api = f"{API_BASE_URL}/users/{auth.user_id}"
    requests_mock.get(api, [{"status_code": 401}, {"json": {"data": []}}])
    FlumeClient(auth, http_session=session).request("GET", api)
    assert [request.method for request in requests_mock.request_history] == [
        "POST",
        "GET",
        "POST",
        "GET",
    ]
    assert all(
        request.headers["User-Agent"] == expected
        for request in requests_mock.request_history
    )
    assert session.headers["User-Agent"] == "ExampleApp/2"


def test_portal_user_agent_on_all_auth_requests(requests_mock):
    """Login, authorization, exchange, refresh and logout are identified."""
    session = Session()
    session.headers["User-Agent"] = "ExampleApp/2"
    requests_mock.get(PORTAL_API_URL + "/account/login", text="<form />")

    def authorize(request, context):
        state = parse_qs(request.text)["state"][0]
        context.status_code = 302
        context.headers["Location"] = (
            f"{PORTAL_REDIRECT_URI}?code=example&state={state}"
        )
        return ""

    requests_mock.post(PORTAL_OAUTH_AUTHORIZE_URL, text=authorize)
    requests_mock.post(PORTAL_OAUTH_TOKEN_URL, json={"data": [dict(CONST_FLUME_TOKEN)]})
    requests_mock.post(PORTAL_API_URL + "/oauth/logout", json={"success": True})
    auth = PortalAuth("u", "p", http_session=session)
    auth.refresh_token()
    auth.logout()
    assert [request.method for request in requests_mock.request_history] == [
        "GET",
        "POST",
        "POST",
        "POST",
        "POST",
    ]
    assert all(
        request.headers["User-Agent"] == f"PyFlumeNG/{__version__} ExampleApp/2"
        for request in requests_mock.request_history
    )
    assert session.headers["User-Agent"] == "ExampleApp/2"


def test_explicit_user_agent_is_preserved_and_identified(requests_mock):
    """The per-request value wins over the session's value without losing identity."""
    session = Session()
    session.headers["User-Agent"] = "ExampleApp/2"
    auth = PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/{auth.user_id}"
    requests_mock.get(url, json={"data": []})
    headers = {"user-agent": "CustomClient/3", "X-Trace": "example"}
    FlumeClient(auth, http_session=session).request("GET", url, headers=headers)
    assert requests_mock.last_request.headers["User-Agent"] == (
        f"PyFlumeNG/{__version__} CustomClient/3"
    )
    assert requests_mock.last_request.headers["X-Trace"] == "example"
    assert session.headers["User-Agent"] == "ExampleApp/2"
    assert headers["user-agent"] == "CustomClient/3"


def test_default_user_agent_identifies_library(requests_mock):
    """A default requests Session still identifies the PyFlumeNG version."""
    auth = PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/{auth.user_id}"
    requests_mock.get(url, json={"data": []})
    FlumeClient(auth).request("GET", url)
    assert requests_mock.last_request.headers["User-Agent"].split()[0] == (
        f"PyFlumeNG/{__version__}"
    )
