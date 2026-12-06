"""Tests for the standalone PyFlumeNG package."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from urllib.parse import parse_qs, urlsplit

import pytest

from pyflumeng import (
    AccuracyResult,
    Budget,
    Device,
    DoNotAlertSchedule,
    FlumeClient,
    FlumeModel,
    FlumeResponse,
    LocationProfileField,
    LocationProfiles,
    Notification,
    NotificationPreference,
    PersonalAuth,
    PortalAuth,
    Span,
    SpanDataPoint,
    UsageAlert,
    UsageAlertQuery,
    UsageAlertRule,
    UsageAlertSchedule,
)
from pyflumeng.auth import PORTAL_OAUTH_AUTHORIZE_URL, PORTAL_OAUTH_TOKEN_URL
from pyflumeng.constants import API_BASE_URL, PORTAL_API_URL, URL_OAUTH_TOKEN
from pyflumeng.errors import FlumeCapabilityError, FlumeRateLimitError
from pyflumeng.rate_limit import RateLimitState

PORTAL_AUTHORIZE_URL = PORTAL_OAUTH_AUTHORIZE_URL
PERSONAL_TOKEN_URL = URL_OAUTH_TOKEN
PORTAL_TOKEN_URL = PORTAL_OAUTH_TOKEN_URL


TOKEN = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJ1c2VyX2lkIjoxMjM0NSwiZXhwIjoyOTk5OTk5OTk3LCJ4IjoiZmFrZSJ9."
    "test-signature-pyflumengng"
)


def token(scope="read"):
    """Return a token fixture with a valid future payload."""
    return {
        "access_token": TOKEN,
        "refresh_token": "refresh-token",
        "scope": scope,
    }


def auth():
    """Return a PersonalAuth without making a token request."""
    return PersonalAuth(
        "user@example.com",
        "password",
        "client-id",
        "client-secret",
        flume_token=token(),
    )


def test_portal_auth_uses_browser_oauth_flow(requests_mock):
    """Portal auth follows login, authorize, and token exchange."""
    requests_mock.get("https://api.flumewater.com/account/login", text="<form />")

    def authorize(request, context):
        state = parse_qs(request.text)["state"][0]
        context.status_code = 302
        context.headers["Location"] = (
            "https://portal.flumewater.com?code=one-time-code&state=" + state
        )
        return ""

    requests_mock.post(PORTAL_AUTHORIZE_URL, text=authorize)
    requests_mock.post(
        PORTAL_TOKEN_URL,
        json={"data": [token("read update delete")], "success": True},
    )

    portal = PortalAuth("user@example.com", "password")

    assert portal.user_id == 12345
    assert portal.authorization_header["authorization"].startswith("Bearer ")
    assert [request.method for request in requests_mock.request_history] == [
        "GET",
        "POST",
        "POST",
    ]
    assert (
        requests_mock.request_history[1]
        .headers["Content-Type"]
        .startswith(
            "application/x-www-form-urlencoded",
        )
    )


def test_personal_auth_refreshes_only_near_expiry(requests_mock):
    """A four-hour personal token does not refresh until two minutes remain."""
    personal = auth()
    assert personal._decoded_token is not None
    personal._decoded_token["exp"] = int(
        (datetime.now(timezone.utc) + timedelta(hours=4)).timestamp()
    )
    requests_mock.post(
        PERSONAL_TOKEN_URL,
        json={"data": [token()], "success": True},
    )

    personal.ensure_valid()
    assert requests_mock.call_count == 0

    personal._decoded_token["exp"] = int(
        (datetime.now(timezone.utc) + timedelta(minutes=1)).timestamp()
    )
    personal.ensure_valid()
    personal.ensure_valid()
    assert requests_mock.call_count == 1


@pytest.mark.parametrize(
    "auth_factory,refresh_url",
    [
        (auth, PERSONAL_TOKEN_URL),
        (
            lambda: PortalAuth("user@example.com", "password", flume_token=token()),
            PORTAL_TOKEN_URL,
        ),
    ],
)
def test_concurrent_validation_refreshes_once(requests_mock, auth_factory, refresh_url):
    """Concurrent expiry checks reuse the token obtained by the first refresh."""
    auth_obj = auth_factory()
    assert auth_obj._decoded_token is not None
    auth_obj._decoded_token["exp"] = int(
        (datetime.now(timezone.utc) + timedelta(seconds=30)).timestamp()
    )
    requests_mock.post(
        refresh_url,
        json={"data": [token()], "success": True},
    )
    barrier = Barrier(8)

    def check():
        barrier.wait()
        auth_obj.ensure_valid()

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(lambda _: check(), range(8)))

    assert requests_mock.call_count == 1


def test_portal_auth_refreshes_five_minutes_before_expiry(requests_mock):
    """Portal auth uses the frontend's five-minute JWT refresh buffer."""
    portal = PortalAuth("user@example.com", "password", flume_token=token())
    assert portal._decoded_token is not None
    portal._decoded_token["exp"] = int(
        (datetime.now(timezone.utc) + timedelta(minutes=6)).timestamp()
    )
    requests_mock.post(
        PORTAL_TOKEN_URL,
        json={"data": [token("read update delete")], "success": True},
    )

    portal.ensure_valid()
    assert requests_mock.call_count == 0

    portal._decoded_token["exp"] = int(
        (datetime.now(timezone.utc) + timedelta(minutes=4)).timestamp()
    )
    portal.ensure_valid()
    assert requests_mock.call_count == 1


def test_portal_logout_revokes_refresh_token_and_clears_auth(requests_mock):
    """Logout mirrors the portal's refresh-token revocation request."""
    requests_mock.post(
        PORTAL_API_URL + "/oauth/logout",
        json={"success": True, "data": []},
    )
    portal = PortalAuth("user@example.com", "password", flume_token=token())

    result = portal.logout()

    assert result["success"] is True
    assert requests_mock.last_request.json() == {"refresh_token": "refresh-token"}
    assert requests_mock.last_request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert requests_mock.last_request.headers["Content-Type"] == "application/json"
    assert portal.token is None
    assert portal.user_id is None
    assert portal.authorization_header is None


def test_client_returns_envelope_and_follows_pagination(requests_mock):
    """The raw client preserves envelopes while list_all flattens pages."""
    first_url = PORTAL_API_URL + "/users/12345/devices"
    next_url = PORTAL_API_URL + "/users/12345/devices?offset=1&limit=1"
    requests_mock.get(
        first_url,
        json={
            "success": True,
            "data": [{"id": "first"}],
            "pagination": {"next": "/users/12345/devices?offset=1&limit=1"},
        },
    )
    requests_mock.get(
        next_url,
        json={"success": True, "data": [{"id": "second"}], "pagination": None},
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    envelope = client.request("GET", "/users/12345/devices", params={"limit": 1})
    devices = client.list_all("/users/12345/devices", {"limit": 1})

    assert envelope["success"] is True
    assert [device["id"] for device in devices] == ["first", "second"]


def test_list_devices_matches_portal_pagination_query(requests_mock):
    """Device listing uses the portal's 2,000-record first page."""
    url = API_BASE_URL + "/users/12345/devices"
    requests_mock.get(url, json={"success": True, "data": [{"id": "device"}]})
    client = FlumeClient(auth())

    devices = client.list_devices(user=True, location=True)

    assert [device.id for device in devices] == ["device"]
    assert requests_mock.last_request.query == (
        "user=true&location=true&limit=2000&offset=0"
    )


def test_client_refreshes_once_after_401(requests_mock):
    """A stale access token is refreshed and the request is retried once."""
    requests_mock.get(
        API_BASE_URL + "/users/12345",
        [
            {"status_code": 401, "json": {"message": "expired"}},
            {"status_code": 200, "json": {"success": True, "data": [{"id": 12345}]}},
        ],
    )
    requests_mock.post(
        PERSONAL_TOKEN_URL,
        json={"data": [token("read refreshed")], "success": True},
    )
    client = FlumeClient(auth())

    assert client.get_user()["id"] == 12345
    assert requests_mock.call_count == 3


def test_rate_limit_exposes_retry_after_and_envelope(requests_mock):
    """429 responses are raised with server retry metadata intact."""
    requests_mock.get(
        API_BASE_URL + "/users/12345",
        status_code=429,
        headers={"Retry-After": "60"},
        json={"success": False, "code": 429, "message": "slow down"},
    )
    client = FlumeClient(auth())

    with pytest.raises(FlumeRateLimitError) as error:
        client.get_user()

    assert error.value.retry_after == "60"
    assert error.value.code == 429


def test_rate_limit_uses_auth_baseline_and_server_headers(requests_mock):
    """Auth type supplies a baseline that live headers can replace."""
    assert auth().rate_limit.limit == 120
    assert (
        PortalAuth("user@example.com", "password", flume_token=token()).rate_limit.limit
        == 72000
    )

    requests_mock.get(
        API_BASE_URL + "/users/12345",
        headers={
            "X-RateLimit-Limit": "17",
            "X-RateLimit-Remaining": "9",
            "X-RateLimit-Reset": "1788685189",
        },
        json={"success": True, "data": [{"id": 12345}]},
    )
    client = FlumeClient(auth())
    client.get_user()

    assert client.rate_limit.limit == 17
    assert client.rate_limit.remaining == 9
    assert client.rate_limit.reset == 1788685189
    assert client.rate_limit.reset_at.tzinfo is not None


def test_rate_limit_state_ignores_invalid_header_values():
    """Malformed optional headers do not destroy known rate-limit state."""
    state = RateLimitState(120)
    state.update_from_headers({"X-RateLimit-Limit": "bad", "Retry-After": "3"})

    assert state.limit == 120
    assert state.retry_after == "3"


def test_portal_rate_limit_is_confirmed_from_response_headers(requests_mock):
    """Portal responses advertise the observed 72,000-request quota."""
    requests_mock.get(
        PORTAL_API_URL + "/users/12345",
        headers={
            "X-RateLimit-Limit": "72000",
            "X-RateLimit-Remaining": "71980",
            "X-RateLimit-Reset": "1788677989",
        },
        json={"success": True, "data": [{"id": 12345}]},
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    client.get_user()

    assert client.rate_limit.limit == 72000
    assert client.rate_limit.remaining == 71980
    assert client.rate_limit.reset == 1788677989


def test_usage_rule_update_uses_portal_endpoint_and_json(requests_mock):
    """Rule updates use the portal-capable endpoint and preserve empty data."""
    url = PORTAL_API_URL + "/users/12345/devices/device/rules/usage-alerts/rule"
    requests_mock.patch(url, json={"success": True, "code": 612, "data": []})
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    result = client.update_usage_alert_rule("device", "rule", {"active": False})

    assert result == []
    assert requests_mock.last_request.json() == {"active": False}


def test_usage_rule_create_and_delete_use_guarded_unprefixed_methods(requests_mock):
    """Rule CRUD uses the normal names while enforcing portal write scope."""
    collection = PORTAL_API_URL + "/users/12345/devices/device/rules/usage-alerts"
    item = collection + "/rule"
    requests_mock.post(collection, json={"success": True, "data": [{"id": "rule"}]})
    requests_mock.delete(item, json={"success": True, "data": []})
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    created = client.create_usage_alert_rule("device", {"name": "Irrigation"})
    deleted = client.delete_usage_alert_rule("device", "rule")

    assert created == [{"id": "rule"}]
    assert deleted == []
    assert requests_mock.request_history[0].json() == {"name": "Irrigation"}

    personal_client = FlumeClient(auth())
    with pytest.raises(FlumeCapabilityError, match="PortalAuth"):
        personal_client.delete_usage_alert_rule("device", "rule")


def test_personal_auth_rejects_portal_rule_write_before_transport(requests_mock):
    """Personal auth reports missing portal capability without an HTTP call."""
    client = FlumeClient(auth())

    with pytest.raises(FlumeCapabilityError, match="PortalAuth"):
        client.update_usage_alert_rule("device", "rule", {"active": False})

    assert requests_mock.call_count == 0


def test_portal_query_batches_and_combines_more_than_ten_queries(requests_mock):
    """Portal queries reproduce the frontend's ten-query request limit."""
    url = PORTAL_API_URL + "/users/12345/devices/device/query"
    requests_mock.post(
        url,
        [
            {"json": {"success": True, "data": [{"first": [{"value": 1}]}]}},
            {"json": {"success": True, "data": [{"second": [{"value": 2}]}]}},
        ],
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )
    queries = [{"request_id": str(index)} for index in range(12)]

    result = client.query("device", {"queries": queries})

    assert len(requests_mock.request_history) == 2
    assert len(requests_mock.request_history[0].json()["queries"]) == 10
    assert len(requests_mock.request_history[1].json()["queries"]) == 2
    assert result[0].to_dict() == {
        "first": [{"value": 1}],
        "second": [{"value": 2}],
    }


def test_portal_resource_wrappers_match_frontend_routes(requests_mock):
    """Named portal wrappers preserve frontend paths, query, and payloads."""
    requests_mock.get(
        PORTAL_API_URL + "/location-profiles",
        json={"success": True, "data": [{"field": "toilet"}]},
    )
    requests_mock.patch(
        PORTAL_API_URL + "/users/12345/devices/device/spans/span",
        json={"success": True, "data": []},
    )
    requests_mock.patch(
        PORTAL_API_URL
        + "/users/12345/devices/device/rules/usage-alerts/rule/do-not-alert-schedules/16158",
        json={"success": True, "data": []},
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    assert client.get_location_profiles()["field"] == "toilet"
    client.update_span("device", "span", {"type": "IRRIGATION"})
    assert requests_mock.request_history[-1].json() == {"type": "IRRIGATION"}
    client.update_rule_schedule("device", "rule", 16158, {"active": False})
    assert requests_mock.last_request.path.endswith(
        "/rules/usage-alerts/rule/do-not-alert-schedules/16158",
    )
    assert requests_mock.last_request.json() == {"active": False}


def test_span_read_matches_live_portal_shape_and_roundtrips(requests_mock):
    """Portal span reads expose the observed fields and typed series points."""
    url = API_BASE_URL + "/users/12345/devices/device/spans"
    payload = {
        "id": "span-id",
        "type": "OUTDOOR",
        "start": "2026-09-06 10:00:00",
        "end": "2026-09-06 10:02:00",
        "data": [
            {"datetime": "2026-09-06 10:00:00", "value": 0},
            {"datetime": "2026-09-06 10:01:00", "value": 1.25},
        ],
        "is_editable": True,
        "max_flowrate": 2.75,
        "mode_gpm": 1.25,
        "origin": "DISAGGREGATION",
        "total": 2.5,
        "value": 2.5,
        "version": "1",
    }
    requests_mock.get(url, json={"success": True, "data": [payload]})

    result = FlumeClient(auth()).list_spans(
        "device",
        "2026-09-06 10:00:00",
        "2026-09-06 11:00:00",
        span_types=["OUTDOOR", "SHOWER"],
    )

    assert len(result) == 1
    assert isinstance(result[0], Span)
    assert isinstance(result[0].data[0], SpanDataPoint)
    assert result[0].data[1].value == 1.25
    assert result[0].to_dict() == payload
    assert requests_mock.last_request.qs["since_datetime"] == ["2026-09-06 10:00:00"]
    assert requests_mock.last_request.qs["until_datetime"] == ["2026-09-06 11:00:00"]
    assert requests_mock.last_request.qs["units"] == ["gallons"]
    sent_query = parse_qs(urlsplit(requests_mock.last_request.url).query)
    assert sent_query["types"] == ["OUTDOOR,SHOWER"]


def test_meter_accuracy_submission_sends_explicit_payload(requests_mock):
    """Accuracy writes send the caller's API payload unchanged."""
    requests_mock.post(
        PORTAL_API_URL + "/users/12345/devices/device/meters/accuracy",
        json={"success": True, "data": []},
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )
    payload = {
        "since_datetime": "2026-09-06 10:00:00",
        "until_datetime": "2026-09-06 11:00:00",
        "since_reading": 100,
        "until_reading": 101,
        "since_image": "before-image",
        "until_image": "after-image",
        "units": "GALLONS",
    }
    client.submit_meter_accuracy("device", payload)
    assert requests_mock.last_request.json() == payload


def test_meter_accuracy_keeps_api_list_shape_and_types_items(requests_mock):
    """Accuracy normalization must not collapse Flume's data list."""
    requests_mock.get(
        API_BASE_URL + "/users/12345/devices/device/meters/accuracy",
        json={
            "success": True,
            "data": [
                {
                    "type": "ACCURACY",
                    "title": None,
                    "description": None,
                },
            ],
        },
    )

    result = FlumeClient(auth()).list_meter_accuracy("device")

    assert isinstance(result, list)
    assert len(result) == 1
    assert isinstance(result[0], AccuracyResult)
    assert result[0].type == "ACCURACY"


def test_portal_list_helpers_follow_pagination(requests_mock):
    """Portal list helpers return all records, not only the first page."""
    base = API_BASE_URL + "/users/12345/devices/device/integrations"
    options = API_BASE_URL + "/users/12345/devices/device/purchase-options"
    requests_mock.get(
        base,
        json={
            "data": [{"id": "one"}],
            "pagination": {"next": "/users/12345/devices/device/integrations?offset=1"},
        },
    )
    requests_mock.get(
        API_BASE_URL + "/users/12345/devices/device/integrations?offset=1",
        json={"data": [{"id": "two"}], "pagination": None},
    )
    requests_mock.get(
        options,
        json={
            "data": [{"id": "option-one"}],
            "pagination": {
                "next": "/users/12345/devices/device/purchase-options?offset=1"
            },
        },
    )
    requests_mock.get(
        API_BASE_URL + "/users/12345/devices/device/purchase-options?offset=1",
        json={"data": [{"id": "option-two"}], "pagination": None},
    )
    client = FlumeClient(auth())

    assert [
        item["id"] for item in client.list_integrations("device", type="SHUTOFF_VALVE")
    ] == [
        "one",
        "two",
    ]
    assert [item["id"] for item in client.list_purchase_options("device")] == [
        "option-one",
        "option-two",
    ]


def test_iter_pages_returns_typed_envelopes(requests_mock):
    """Pagination can be consumed page-by-page with response metadata."""
    url = API_BASE_URL + "/users/12345/devices"
    requests_mock.get(
        url,
        json={
            "success": True,
            "data": [{"id": "one"}],
            "pagination": {"next": "/users/12345/devices?offset=1"},
        },
    )
    requests_mock.get(
        API_BASE_URL + "/users/12345/devices?offset=1",
        json={"success": True, "data": [{"id": "two"}], "pagination": None},
    )

    pages = list(FlumeClient(auth()).iter_pages(url, model=Device))

    assert pages[0].data[0].id == "one"
    assert pages[0].next_url.endswith("offset=1")
    assert pages[1].data[0].id == "two"


def test_iter_pages_rejects_repeated_links(requests_mock):
    """A broken server pagination link cannot hang the client."""
    url = API_BASE_URL + "/users/12345/devices"
    requests_mock.get(
        url,
        json={"data": [], "pagination": {"next": "/users/12345/devices"}},
    )

    with pytest.raises(RuntimeError, match="repeated next link"):
        list(FlumeClient(auth()).iter_pages(url))


def test_models_follow_portal_shapes_and_preserve_unknown_fields():
    """Models expose portal behavior without dropping future fields."""
    rule = UsageAlertRule(
        {
            "id": 10,
            "duration": 125,
            "notify_every": 1500,
            "shutoff_config": {"active": True},
            "future_portal_field": {"enabled": True},
        },
    )
    device = Device({"id": "device", "future_device_field": "kept"})

    assert rule.shutoff_config.active is True
    assert rule["future_portal_field"] == {"enabled": True}
    assert device.to_dict()["future_device_field"] == "kept"
    assert isinstance(Budget({"id": 1}), Budget)


def test_budget_model_preserves_api_fields():
    """Budget objects expose the server's fields without derived dashboard state."""
    payload = {
        "id": "budget",
        "value": 1000,
        "actual": 375.5,
        "thresholds": [750, 1000],
    }
    budget = Budget(payload)
    assert budget.value == 1000
    assert budget.actual == 375.5
    assert budget.thresholds == [750, 1000]
    assert budget.to_dict() == payload


def test_rule_nested_schedules_round_trip_as_portal_models():
    """Usage-alert schedules are typed and serialize back to API-shaped data."""
    rule = UsageAlertRule(
        {
            "id": 1,
            "schedules": [
                {
                    "schedule_id": 16158,
                    "active": True,
                    "name": "Grass Watering",
                    "description": "Suppress alerts while irrigation runs",
                },
            ],
        },
    )

    assert isinstance(rule.schedules[0], UsageAlertSchedule)
    assert rule.schedules[0].name == "Grass Watering"
    assert rule.schedules[0].active is True
    assert rule.to_dict()["schedules"][0]["schedule_id"] == 16158


def test_sparse_notification_extra_preserves_api_shape_on_round_trip():
    """Typed defaults stay readable without inventing omitted API fields."""
    payload = {
        "id": 42,
        "extra": {
            "event_rule_name": "High Flow",
            "query": {
                "bucket": "MINUTE",
                "request_id": "notification_query",
            },
        },
    }

    notification = Notification(payload)

    assert notification.extra is not None
    assert notification.extra.percentage is None
    assert notification.extra.advanced_low_flow is False
    assert notification.extra.query is not None
    assert notification.extra.query.tz == ""
    assert notification.to_dict() == payload


def test_full_do_not_alert_schedule_allows_null_updated_datetime():
    """The full schedule resource is distinct from a rule's compact association."""
    schedule = DoNotAlertSchedule(
        {
            "id": 16158,
            "updated_datetime": None,
            "rrule_obj": {
                "tzid": "America/Los_Angeles",
                "dtstart": "2026-09-06T08:00:00",
                "freq": "WEEKLY",
                "interval": 1,
                "byweekday": ["SU"],
                "byhour": 8,
                "byminute": 0,
                "bysecond": 0,
            },
        },
    )

    assert schedule.updated_datetime is None
    assert schedule.rrule_obj.freq == "WEEKLY"


def test_do_not_alert_schedule_has_single_resource_read_and_guarded_writes(
    requests_mock,
):
    """DNA schedule CRUD has coherent unprefixed helpers and portal write guards."""
    collection = PORTAL_API_URL + "/users/12345/devices/device/do-not-alert-schedules"
    url = collection + "/16158"
    requests_mock.get(
        url,
        json={"success": True, "data": [{"id": 16158, "name": "Irrigation"}]},
    )
    requests_mock.post(
        collection,
        json={"success": True, "data": [{"id": 16158, "name": "Irrigation"}]},
    )
    requests_mock.patch(url, json={"success": True, "data": []})
    requests_mock.delete(url, json={"success": True, "data": []})
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    schedule = client.get_do_not_alert_schedule("device", 16158)
    created = client.create_do_not_alert_schedule("device", {"name": "Irrigation"})
    client.update_do_not_alert_schedule("device", 16158, {"name": "Sprinklers"})
    deleted = client.delete_do_not_alert_schedule("device", 16158)

    assert isinstance(schedule, DoNotAlertSchedule)
    assert schedule.name == "Irrigation"
    assert created == [{"id": 16158, "name": "Irrigation"}]
    assert requests_mock.request_history[2].json() == {"name": "Sprinklers"}
    assert deleted == []

    personal_client = FlumeClient(auth())
    with pytest.raises(FlumeCapabilityError, match="PortalAuth"):
        personal_client.create_do_not_alert_schedule("device", {"name": "blocked"})


def test_portal_read_aliases_use_working_user_scoped_routes(requests_mock):
    """Portal read aliases do not call the invalid guessed root routes."""
    requests_mock.get(
        PORTAL_API_URL + "/users/12345/devices",
        json={"success": True, "data": [{"id": "device"}]},
    )
    requests_mock.get(
        PORTAL_API_URL + "/users/12345/notifications",
        json={"success": True, "data": [{"id": "notice"}]},
    )
    requests_mock.get(
        PORTAL_API_URL + "/users/12345/devices/device/query/active",
        json={"success": True, "data": [{"active": True, "gpm": 1.5}]},
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    assert client.list_devices()[0].id == "device"
    assert client.list_notifications()[0].id == "notice"
    assert client.get_current_flow("device").gpm == 1.5

    assert client.base_url == PORTAL_API_URL


def test_portal_services_match_frontend_user_scoped_routes(requests_mock):
    """Portal services use the user prefix applied by the frontend fetch layer."""
    requests_mock.post(
        PORTAL_API_URL + "/users/12345/locations",
        json={"success": True, "data": [{"id": "location"}]},
    )
    requests_mock.patch(
        PORTAL_API_URL + "/users/12345/notifications/notice",
        json={"success": True, "data": []},
    )
    requests_mock.post(
        PORTAL_API_URL + "/users/12345/locations/location/access",
        json={"success": True, "data": []},
    )
    requests_mock.get(
        PORTAL_API_URL + "/users/12345/clients",
        json={"success": True, "data": [{"name": "client"}]},
    )
    client = FlumeClient(
        PortalAuth(
            "user@example.com", "password", flume_token=token("read update delete")
        )
    )

    client.create_location({"name": "test"})
    client.update_notification("notice", {"read": True})
    client.grant_location_access("location", {"email_address": "guest@example.com"})
    assert client.list_clients()[0].name == "client"

    assert [request.path for request in requests_mock.request_history] == [
        "/users/12345/locations",
        "/users/12345/notifications/notice",
        "/users/12345/locations/location/access",
        "/users/12345/clients",
    ]


def test_client_returns_typed_models(requests_mock):
    """Named client helpers return models while request retains the envelope."""
    requests_mock.get(
        API_BASE_URL + "/users/12345/devices",
        json={"success": True, "data": [{"id": "device", "connected": True}]},
    )
    requests_mock.get(
        API_BASE_URL + "/users/12345/devices/device/rules/usage-alerts/rule",
        json={"success": True, "data": [{"id": "rule", "duration": 30}]},
    )
    client = FlumeClient(auth())

    devices = client.list_all("/users/12345/devices", {"limit": 50}, Device)
    rule = client.get_usage_alert_rule("device", "rule")

    assert isinstance(devices[0], Device)
    assert devices[0].connected is True
    assert isinstance(rule, UsageAlertRule)
    assert rule.duration == 30


def test_response_returns_typed_envelope_and_metadata(requests_mock):
    """Typed response envelopes preserve mutation metadata and data models."""
    requests_mock.patch(
        API_BASE_URL + "/users/12345/devices/device/rules/usage-alerts/rule",
        json={
            "success": True,
            "code": 612,
            "message": "Record successfully updated",
            "http_code": 200,
            "data": [{"id": "rule", "active": False}],
            "count": 1,
        },
    )
    response = FlumeClient(auth()).response(
        "PATCH",
        "/users/12345/devices/device/rules/usage-alerts/rule",
        model=UsageAlertRule,
        json={"active": False},
    )

    assert isinstance(response, FlumeResponse)
    assert response.code == 612
    assert response.message == "Record successfully updated"
    assert isinstance(response.data[0], UsageAlertRule)
    assert response.data[0].active is False


def test_list_spans_rejects_string_span_types(requests_mock):
    """A single string must not be split into one-character span types."""
    url = API_BASE_URL + "/users/12345/devices/device/spans"
    requests_mock.get(url, json={"success": True, "data": []})
    client = FlumeClient(auth())

    with pytest.raises(TypeError, match="span_types"):
        client.list_spans(
            "device",
            "2026-09-06 10:00:00",
            "2026-09-06 11:00:00",
            span_types="OUTDOOR",  # type: ignore[arg-type]
        )


def test_nested_model_mappings_are_isolated_from_flume_model_base():
    """Forward-declared nested mappings must never contaminate unrelated models."""
    from pyflumeng import User

    assert FlumeModel.nested == {}
    assert User.nested == {"plan": User.nested["plan"]}
    assert Notification.nested == {"extra": Notification.nested["extra"]}
    assert Span.nested == {"data": SpanDataPoint}


def test_subscription_bitmask_update_preserves_unknown_bits(requests_mock):
    """Consumers can update the API's bitmask without losing unknown values."""
    url = PORTAL_API_URL + "/users/12345/subscriptions/sub"
    requests_mock.get(
        url,
        json={"success": True, "data": [{"id": "sub", "notification_types": 127}]},
    )
    requests_mock.patch(url, json={"success": True, "data": []})
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    subscription = client.get_subscription("sub")
    assert subscription is not None
    mask = subscription.notification_types & ~int(NotificationPreference.BATTERY)
    assert mask == 111
    assert mask & 64 == 64
    client.update_subscription("sub", {"notification_types": mask})
    assert requests_mock.last_request.json() == {"notification_types": 111}


def test_usage_alert_history_has_typed_query_windows(requests_mock):
    """The user usage-alert feed exposes its nested query as a typed model."""
    url = PORTAL_API_URL + "/users/12345/usage-alerts"
    requests_mock.get(
        url,
        json={
            "success": True,
            "data": [
                {
                    "id": 7,
                    "device_id": "device",
                    "triggered_datetime": "2026-09-06T20:15:00.000Z",
                    "flume_leak": True,
                    "event_rule_name": "High Flow",
                    "query": {
                        "request_id": "alert",
                        "bucket": "MIN",
                        "since_datetime": "2026-09-06 13:00:00",
                        "until_datetime": "2026-09-06 13:30:00",
                        "tz": "America/Los_Angeles",
                    },
                }
            ],
        },
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    history = client.list_usage_alerts()

    assert isinstance(history[0], UsageAlert)
    assert isinstance(history[0].query, UsageAlertQuery)
    assert history[0].query.since_datetime == "2026-09-06 13:00:00"
    assert history[0].query.until_datetime == "2026-09-06 13:30:00"
    assert history[0].event_rule_name == "High Flow"


def test_portal_resources_expose_endpoint_operations_and_typed_results(requests_mock):
    """Subscriptions, sharing, spans, profiles, and accuracy use direct endpoints."""
    requests_mock.get(
        PORTAL_API_URL + "/users/12345/subscriptions",
        json={
            "data": [
                {"id": "normal", "notification_types": 127},
                {
                    "id": "emergency",
                    "emergency_contact": True,
                    "alert_info": {"type": "email", "info": "helper@example.com"},
                },
            ]
        },
    )
    requests_mock.post(
        PORTAL_API_URL + "/users/12345/locations/location/subscriptions",
        json={"success": True, "data": []},
    )
    requests_mock.post(
        PORTAL_API_URL + "/users/12345/locations/location/access",
        json={"success": True, "data": []},
    )
    requests_mock.patch(
        PORTAL_API_URL + "/users/12345/devices/device/spans/span",
        json={"success": True, "data": []},
    )
    requests_mock.get(
        PORTAL_API_URL + "/location-profiles",
        json={
            "data": [
                {
                    "residents": {"display": "Residents"},
                    "indoor": [{"field": "toilet", "display": "Toilet"}],
                }
            ]
        },
    )
    requests_mock.get(
        PORTAL_API_URL + "/users/12345/devices/device/meters/accuracy",
        json={"data": [{"type": "ACCURACY"}]},
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    contacts = client.list_subscriptions()
    assert len(contacts) == 2
    assert contacts[1].emergency_contact is True
    assert contacts[1].alert_info.info == "helper@example.com"
    contact_payload = {
        "contact_name": "Helper",
        "alert_info": {"type": "email", "info": "helper@example.com"},
        "notification_types": 1,
        "emergency_contact": True,
    }
    client.create_location_subscription("location", contact_payload)
    assert requests_mock.last_request.json() == contact_payload
    client.grant_location_access("location", {"email_address": "guest@example.com"})
    assert requests_mock.last_request.json() == {"email_address": "guest@example.com"}
    client.update_span("device", "span", {"type": "IRRIGATION"})
    assert requests_mock.last_request.json() == {"type": "IRRIGATION"}
    profiles = client.get_location_profiles()
    assert isinstance(profiles, LocationProfiles)
    assert isinstance(profiles.indoor[0], LocationProfileField)
    assert profiles.indoor[0].field == "toilet"
    accuracy = client.list_meter_accuracy("device")
    assert isinstance(accuracy[0], AccuracyResult)


@pytest.mark.parametrize(
    "operation",
    [
        lambda client: client.create_budget("device", {"type": "DAILY", "value": 1}),
        lambda client: client.update_budget("device", "budget", {"value": 2}),
        lambda client: client.delete_budget("device", "budget"),
        lambda client: client.create_location_subscription("location", {}),
        lambda client: client.update_subscription("subscription", {}),
        lambda client: client.delete_subscription("subscription"),
        lambda client: client.grant_location_access("location", {}),
        lambda client: client.revoke_location_access("location", "access"),
        lambda client: client.update_span("device", "span", {"type": "OUTDOOR"}),
        lambda client: client.submit_meter_accuracy("device", {}),
    ],
)
def test_audited_portal_mutations_reject_personal_auth_before_transport(
    requests_mock, operation
):
    """Unprefixed portal mutation helpers cannot silently write with PersonalAuth."""
    client = FlumeClient(auth())

    with pytest.raises(FlumeCapabilityError, match="PortalAuth"):
        operation(client)

    assert requests_mock.call_count == 0
