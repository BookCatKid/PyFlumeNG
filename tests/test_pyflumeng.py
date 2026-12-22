"""Tests for the standalone PyFlumeNG package."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from urllib.parse import parse_qs, urlsplit

import pytest

import pyflumeng
from pyflumeng import (
    AccuracyResult,
    Budget,
    BudgetPeriod,
    Device,
    DoNotAlertSchedule,
    DoNotAlertWeekday,
    FlumeClient,
    FlumeModel,
    FlumeResponse,
    LocationProfileField,
    LocationProfiles,
    Notification,
    NotificationPreference,
    NotificationUsageDetail,
    PersonalAuth,
    PortalAuth,
    Span,
    SpanDataPoint,
    Subscription,
    UsageAlert,
    UsageAlertQuery,
    UsageAlertRule,
    UsageAlertSchedule,
    UsageBreakdown,
    UsageBreakdownCategory,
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

    result = client.set_usage_alert_rule_active("device", "rule", False)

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
        client.set_usage_alert_rule_active("device", "rule", False)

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
    client.update_span_type("device", "span", "IRRIGATION")
    assert requests_mock.request_history[-1].json() == {"type": "IRRIGATION"}
    client.toggle_usage_alert_schedule("device", "rule", 16158, False)
    assert requests_mock.last_request.path.endswith(
        "/rules/usage-alerts/rule/do-not-alert-schedules/16158",
    )
    assert requests_mock.last_request.json() == {"active": False}


def test_rule_schedule_collection_request(requests_mock):
    url = (
        PORTAL_API_URL
        + "/users/12345/devices/device/rules/usage-alerts/rule/do-not-alert-schedules"
    )
    requests_mock.patch(url, json={"data": []})
    client = FlumeClient(PortalAuth("u", "p", flume_token=token()))
    payload = {"schedule_id": 16158, "active": False}
    client.update_rule_schedules("device", "rule", payload)
    assert requests_mock.last_request.url == url
    assert requests_mock.last_request.json() == payload


def test_delete_integration_supports_item_and_collection_routes(requests_mock):
    """Deleting an integration uses the requested route and optional API body."""
    url = PORTAL_API_URL + "/users/12345/devices/device/integrations"
    requests_mock.delete(url, json={"data": []})
    requests_mock.delete(url + "/shutoff", json={"data": []})
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    assert client.delete_integration("device", "shutoff") == []
    assert requests_mock.last_request.url == url + "/shutoff"
    assert client.delete_integration("device", payload={"type": "SHUTOFF_VALVE"}) == []
    assert requests_mock.last_request.url == url
    assert requests_mock.last_request.json() == {"type": "SHUTOFF_VALVE"}


@pytest.mark.parametrize(
    "integration_id,payload", [(None, None), (None, {}), ("", None), ("  ", None)]
)
def test_delete_integration_requires_selector(requests_mock, integration_id, payload):
    client = FlumeClient(PortalAuth("u", "p", flume_token=token()))
    with pytest.raises(ValueError, match="integration_id"):
        client.delete_integration("device", integration_id, payload=payload)
    assert requests_mock.call_count == 0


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


def test_usage_breakdown_matches_live_portal_rollup_and_total_query(requests_mock):
    """Breakdown uses whole-house SUM and derives Indoor from live raw spans."""
    requests_mock.get(
        PORTAL_API_URL + "/users/12345/devices/device/spans",
        json={
            "success": True,
            "data": [
                {"id": "1", "type": "IRRIGATION", "total": 1732.58617265},
                {"id": "2", "type": "OUTDOOR", "total": 4.3016936},
                {"id": "3", "type": "SHOWER", "total": 429.9163192},
                {"id": "4", "type": "TOILET", "total": 228.4642123},
                {"id": "5", "type": "CLOTHES_WASHER", "total": 224.0676284},
                {"id": "6", "type": "DISH_WASHER", "total": 13.26882695},
            ],
        },
    )
    query_url = PORTAL_API_URL + "/users/12345/devices/device/query"
    requests_mock.post(
        query_url,
        json={
            "success": True,
            "data": [{"usage_breakdown_total": [{"value": 3645.51}]}],
        },
    )
    requests_mock.get(
        PORTAL_API_URL + "/users/12345/locations/location/span-types",
        json={
            "success": True,
            "data": [
                {
                    "name": "OUTDOOR",
                    "display_name": "Outdoor Unknown",
                    "labeled_as": "Outdoor (Other)",
                    "can_view": True,
                },
                {"name": "INDOOR", "display_name": "Indoor", "can_view": True},
                {"name": "SHOWER", "display_name": "Shower", "can_view": True},
                {"name": "TOILET", "display_name": "Toilet", "can_view": True},
                {
                    "name": "CLOTHES_WASHER",
                    "display_name": "Clothes Washer",
                    "can_view": True,
                },
                {
                    "name": "DISH_WASHER",
                    "display_name": "Dishwasher",
                    "can_view": True,
                },
                {
                    "name": "FUTURE_FIXTURE",
                    "display_name": "Future Fixture",
                    "can_view": True,
                },
            ],
        },
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    breakdown = client.get_usage_breakdown(
        "device",
        "2026-09-01 00:00:00",
        "2026-09-06 23:59:59",
        location_id="location",
    )

    assert isinstance(breakdown, UsageBreakdown)
    assert isinstance(breakdown.categories[0], UsageBreakdownCategory)
    assert breakdown.total_usage == pytest.approx(3645.51)
    assert [category.type for category in breakdown.categories] == [
        "OUTDOOR",
        "INDOOR",
        "SHOWER",
        "TOILET",
        "CLOTHES_WASHER",
        "DISH_WASHER",
    ]
    assert breakdown.category("OUTDOOR").usage == pytest.approx(1736.88786625)
    assert breakdown.category("OUTDOOR").display_name == "Outdoor"
    assert breakdown.category("INDOOR").span_count == 0
    assert breakdown.category("INDOOR").usage == pytest.approx(1012.9051469)
    assert [category.rounded_percentage for category in breakdown.categories] == [
        48,
        28,
        12,
        6,
        6,
        0,
    ]
    assert breakdown.category("clothes_washer").usage == pytest.approx(224.0676284)
    assert breakdown.category("DISH_WASHER").display_name == "Dishwasher"
    assert requests_mock.call_count == 3
    sent_query = parse_qs(urlsplit(requests_mock.request_history[1].url).query)
    assert "FUTURE_FIXTURE" in sent_query["types"][0].split(",")
    assert "IRRIGATION" in sent_query["types"][0].split(",")
    assert requests_mock.request_history[2].url == query_url
    assert requests_mock.request_history[2].json() == {
        "queries": [
            {
                "request_id": "usage_breakdown_total",
                "bucket": "MIN",
                "group_multiplier": 6,
                "since_datetime": "2026-09-01 00:00:00",
                "until_datetime": "2026-09-06 23:59:59",
                "operation": "SUM",
                "units": "GALLONS",
            }
        ]
    }


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        (["SHOWER"], {"SHOWER": 10}),
        (["INDOOR"], {"INDOOR": 5}),
        (["IRRIGATION"], {"OUTDOOR": 85}),
        (["OUTDOOR"], {"OUTDOOR": 85}),
        (["outdoor", "INDOOR"], {"OUTDOOR": 85, "INDOOR": 5}),
        (["IRRIGATION", "OUTDOOR"], {"OUTDOOR": 85}),
        (["SHOWER", "INDOOR"], {"SHOWER": 10, "INDOOR": 5}),
    ],
)
def test_filtered_breakdown_does_not_count_omitted_spans_as_indoor(
    requests_mock, filters, expected
):
    def spans(request, context):
        types = request.qs["types"][0].upper().split(",")
        return {
            "data": [
                {"type": key, "total": total}
                for key, total in [("SHOWER", 10), ("IRRIGATION", 75), ("OUTDOOR", 10)]
                if key in types
            ]
        }

    url = PORTAL_API_URL + "/users/12345/devices/device"
    requests_mock.get(url + "/spans", json=spans)
    requests_mock.post(
        url + "/query", json={"data": [{"usage_breakdown_total": [{"value": 100}]}]}
    )
    client = FlumeClient(PortalAuth("u", "p", flume_token=token()))
    breakdown = client.get_usage_breakdown(
        "device", "2026-09-01 09:15:00", "2026-09-01 10:25:00", span_types=filters
    )
    assert requests_mock.last_request.json()["queries"][0]["bucket"] == "MIN"
    assert breakdown.total_usage == 100
    assert {c.type: c.usage for c in breakdown.categories} == expected


def test_usage_breakdown_without_spans_does_not_infer_indoor(requests_mock):
    requests_mock.get(
        PORTAL_API_URL + "/users/12345/devices/device/spans",
        json={"data": []},
    )
    requests_mock.post(
        PORTAL_API_URL + "/users/12345/devices/device/query",
        json={"data": [{"usage_breakdown_total": [{"value": 123.0}]}]},
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    breakdown = client.get_usage_breakdown(
        "device", "2026-12-01 00:00:00", "2026-12-02 00:00:00"
    )

    assert breakdown.total_usage == 123.0
    assert breakdown.categories == []


def test_portal_accuracy_payload_wrapper(requests_mock):
    """The accuracy helper constructs the same fields as the portal form."""
    requests_mock.post(
        PORTAL_API_URL + "/users/12345/devices/device/meters/accuracy",
        json={"success": True, "data": []},
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    client.submit_meter_accuracy_readings(
        "device",
        "2026-09-06 10:00:00",
        "2026-09-06 11:00:00",
        100,
        101,
        "data:image/jpeg;base64,before-image",
        "data:image/png;base64,after-image",
        "GALLONS",
    )

    assert requests_mock.last_request.json() == {
        "since_datetime": "2026-09-06 10:00:00",
        "until_datetime": "2026-09-06 11:00:00",
        "since_reading": 100,
        "until_reading": 101,
        "since_image": "before-image",
        "until_image": "after-image",
        "units": "GALLONS",
    }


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

    assert [item["id"] for item in client.list_shutoff_integrations("device")] == [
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


def test_pagination_preserves_filters_and_respects_server_page_controls(requests_mock):
    url = API_BASE_URL + "/users/12345/devices"
    requests_mock.get(
        url,
        json={
            "data": [{"id": "one"}],
            "pagination": {"next": "/users/12345/devices?offset=5&limit=5"},
        },
    )
    requests_mock.get(url + "?offset=5&limit=5", json={"data": [{"id": "two"}]})

    client = FlumeClient(auth())
    assert [
        device.id for device in client.list_devices(limit=10, list_shared=False)
    ] == [
        "one",
        "two",
    ]
    first = parse_qs(urlsplit(requests_mock.request_history[0].url).query)
    second = parse_qs(urlsplit(requests_mock.request_history[1].url).query)
    assert first["limit"] == ["10"]
    assert second["offset"] == ["5"]
    assert second["limit"] == ["5"]
    assert second["list_shared"] == ["false"]
    assert second["location"] == ["true"]
    assert second["user"] == ["true"]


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

    assert rule.duration_hour_min == {"hour": 2, "min": 5}
    assert rule.notify_every_day_hour == {"day": 1, "hour": 1}
    assert rule.shutoff_config.active is True
    assert rule["future_portal_field"] == {"enabled": True}
    assert device.to_dict()["future_device_field"] == "kept"
    assert isinstance(Budget({"id": 1}), Budget)


def test_budget_progress_helpers_expose_used_target_and_percentage():
    """Budget helpers provide dashboard-ready progress without changing API data."""
    budget = Budget({"id": 1, "value": 1000, "actual": 375.5})
    over = Budget({"id": 2, "value": 100, "actual": 125})
    pending = Budget({"id": 3, "value": 0})

    assert budget.target == 1000.0
    assert budget.used == 375.5
    assert budget.remaining == 624.5
    assert budget.percentage_used == pytest.approx(37.55)
    assert budget.is_over_budget is False
    assert over.remaining == -25.0
    assert over.percentage_used == 125.0
    assert over.is_over_budget is True
    assert pending.used is None
    assert pending.percentage_used is None
    assert pending.is_over_budget is None
    assert budget.to_dict() == {"id": 1, "value": 1000, "actual": 375.5}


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


def test_get_notification_filters_collection_because_item_get_is_not_supported(
    requests_mock,
):
    """Single-notification reads use the collection route seen on the live API."""
    requests_mock.get(
        PORTAL_API_URL + "/users/12345/notifications",
        json={
            "success": True,
            "data": [{"id": "first", "read": False}, {"id": "wanted", "read": True}],
            "pagination": None,
        },
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    notification = client.get_notification("wanted")

    assert notification is not None
    assert notification.id == "wanted"
    assert requests_mock.call_count == 1
    assert requests_mock.last_request.path == "/users/12345/notifications"
    assert "read" not in parse_qs(urlsplit(requests_mock.last_request.url).query)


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
            span_types="OUTDOOR",
        )


def test_nested_model_mappings_are_isolated_from_flume_model_base():
    """Forward-declared nested mappings must never contaminate unrelated models."""
    from pyflumeng import User

    assert FlumeModel.nested == {}
    assert User.nested == {"plan": User.nested["plan"]}
    assert Notification.nested == {"extra": Notification.nested["extra"]}
    assert Span.nested == {"data": SpanDataPoint}


def test_notification_preferences_preserve_unknown_live_bits(requests_mock):
    """Toggling a known bit keeps the live unnamed bit 64 intact."""
    url = PORTAL_API_URL + "/users/12345/subscriptions/sub"
    requests_mock.get(
        url,
        json={
            "success": True,
            "data": [
                {
                    "id": "sub",
                    "alert_type": "EMAIL",
                    "notification_types": 127,
                    "emergency_contact": False,
                }
            ],
        },
    )
    requests_mock.patch(url, json={"success": True, "data": []})
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    mask = client.set_subscription_notification_preference(
        "sub", NotificationPreference.BATTERY, False
    )

    assert mask == 111
    assert mask & 64 == 64
    assert requests_mock.last_request.json() == {"notification_types": 111}
    subscription = Subscription({"notification_types": 127})
    assert subscription.unknown_notification_bits == 64
    subscription.set_notification_preference(NotificationPreference.DEVICE_MOVED, False)
    assert subscription.notification_types == 95
    assert subscription.unknown_notification_bits == 64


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
    assert history[0].query.duration_minutes == 30
    assert history[0].event_rule_name == "High Flow"


def test_notification_usage_detail_matches_portal_avg_requery(requests_mock):
    """Usage notifications are enriched with the audited AVG query protocol."""
    query_url = PORTAL_API_URL + "/users/12345/devices/device/query"
    requests_mock.post(
        query_url,
        json={
            "success": True,
            "data": [{"notification_detail": [{"value": 6.54}]}],
        },
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )
    notification = Notification(
        {
            "id": "notice",
            "device_id": "device",
            "extra": {
                "advanced_low_flow": False,
                "event_rule_name": "High Flow",
                "query": {
                    "request_id": "stored-request",
                    "bucket": "MIN",
                    "since_datetime": "2026-09-06 13:00:00",
                    "until_datetime": "2026-09-06 13:30:00",
                    "tz": "America/Los_Angeles",
                },
            },
        }
    )

    detail = client.get_notification_usage_detail(notification)

    assert isinstance(detail, NotificationUsageDetail)
    assert detail.average_gpm == 6.54
    assert detail.duration_minutes == 30
    assert detail.tz == "America/Los_Angeles"
    assert requests_mock.last_request.json() == {
        "queries": [
            {
                "request_id": "notification_detail",
                "bucket": "MIN",
                "since_datetime": "2026-09-06 13:00:00",
                "until_datetime": "2026-09-06 13:30:00",
                "operation": "AVG",
                "units": "GALLONS",
            }
        ]
    }


def test_notification_usage_detail_is_safe_for_sparse_notification():
    """Budget/general notifications without a usage query do not trigger re-query work."""
    client = FlumeClient(auth())
    notification = Notification(
        {"id": "budget", "extra": {"budget_type": "MONTHLY", "percentage": 90}}
    )

    assert client.build_notification_usage_query(notification) is None
    assert client.get_notification_usage_detail(notification) is None


def test_usage_rule_payload_builder_validates_portal_limits_and_smart_leak_fields():
    """Rule helpers enforce the current portal form and Smart Leak edit semantics."""
    payload = pyflumeng.build_usage_alert_rule_payload(
        "Irrigation",
        4.5,
        10,
        notify_every=1440,
        shutoff_active=True,
    )
    assert payload == {
        "active": True,
        "duration": 10,
        "notify_every": 1440,
        "advanced_low_flow": False,
        "name": "Irrigation",
        "flow_rate": 4.5,
        "shutoff_config": {"active": True},
    }

    smart = pyflumeng.build_smart_leak_rule_payload(30, notify_every=60)
    assert smart == {
        "active": True,
        "duration": 30,
        "notify_every": 60,
        "advanced_low_flow": True,
    }
    assert "name" not in smart
    assert "flow_rate" not in smart
    assert "shutoff_config" not in smart

    with pytest.raises(ValueError, match="32"):
        pyflumeng.build_usage_alert_rule_payload("x" * 33, 1, 10)
    with pytest.raises(ValueError, match="40.9"):
        pyflumeng.build_usage_alert_rule_payload("Rule", 41, 10)
    with pytest.raises(ValueError, match="1439"):
        pyflumeng.build_usage_alert_rule_payload("Rule", 1, 4)


def test_usage_rule_payload_builder_enforces_live_repeat_interval_constraint():
    """Custom rules require repeat notifications at least twice the duration."""
    defaulted = pyflumeng.build_usage_alert_rule_payload("Rule", 5, 15)
    assert defaulted["notify_every"] == 30

    boundary = pyflumeng.build_usage_alert_rule_payload(
        "Boundary",
        40.9,
        1439,
        notify_every=2878,
        active=False,
    )
    assert boundary["flow_rate"] == 40.9
    assert boundary["duration"] == 1439
    assert boundary["notify_every"] == 2878
    assert boundary["active"] is False

    with pytest.raises(ValueError, match="twice duration"):
        pyflumeng.build_usage_alert_rule_payload("Rule", 5, 15, notify_every=0)
    with pytest.raises(ValueError, match="twice duration"):
        pyflumeng.build_usage_alert_rule_payload("Rule", 5, 15, notify_every=29)
    with pytest.raises(ValueError, match="twice duration"):
        pyflumeng.build_usage_alert_rule_payload(
            "Boundary", 40.9, 1439, notify_every=2877
        )


def test_configured_usage_rule_create_uses_safe_dynamic_repeat_default(requests_mock):
    """Configured create must not send the backend-invalid historical zero default."""
    url = PORTAL_API_URL + "/users/12345/devices/device/rules/usage-alerts"
    requests_mock.post(url, json={"success": True, "data": [{"id": "temp"}]})
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    client.create_usage_alert_rule_configured(
        "device",
        "Temporary Rule",
        5,
        15,
        active=False,
    )

    assert requests_mock.last_request.json() == {
        "active": False,
        "duration": 15,
        "notify_every": 30,
        "advanced_low_flow": False,
        "name": "Temporary Rule",
        "flow_rate": 5.0,
    }


def test_do_not_alert_builder_matches_weekly_portal_model_and_omits_empty_spans():
    """DNA builder validates times/days and reproduces the portal schedule model."""
    payload = pyflumeng.build_do_not_alert_schedule_payload(
        "Watering",
        "04:00",
        "06:00:00",
        [DoNotAlertWeekday.SUNDAY, "TU"],
        interval=2,
    )
    assert payload == {
        "name": "Watering",
        "description": "",
        "start_time": "04:00:00",
        "end_time": "06:00:00",
        "rrule_obj": {
            "tzid": "",
            "dtstart": "",
            "freq": "WEEKLY",
            "interval": 2,
            "byweekday": ["SU", "TU"],
            "byhour": 0,
            "byminute": 0,
            "bysecond": 0,
        },
    }
    assert "span_types" not in payload

    with pytest.raises(ValueError, match="4 minutes"):
        pyflumeng.build_do_not_alert_schedule_payload(
            "Too short", "04:00", "04:03", ["MO"]
        )
    with pytest.raises(ValueError, match="1 and 10"):
        pyflumeng.build_do_not_alert_schedule_payload(
            "Bad repeat", "04:00", "06:00", ["MO"], interval=11
        )
    with pytest.raises(ValueError, match="weekdays"):
        pyflumeng.build_do_not_alert_schedule_payload(
            "Bad day", "04:00", "06:00", ["XX"]
        )


def test_budget_payload_uses_portal_percentage_conversion():
    """Budget UX stays percentage-based while API thresholds remain absolute usage."""
    payload = pyflumeng.build_budget_payload(
        "Monthly Budget",
        BudgetPeriod.MONTHLY,
        18700,
        threshold_percentages=(90, 100),
    )

    assert payload == {
        "name": "Monthly Budget",
        "type": "MONTHLY",
        "value": 18700.0,
        "thresholds": [16830, 18700],
        "recur_multiplier": 1,
    }
    budget = Budget({"value": 18700, "thresholds": [16830, 18700]})
    assert budget.threshold_percentages == [90, 100]

    # JavaScript Math.round(2.5) is 3; Python round(2.5) would be 2.
    tie = pyflumeng.build_budget_payload(
        "Tie",
        BudgetPeriod.DAILY,
        10,
        threshold_percentages=(25,),
    )
    assert tie["thresholds"] == [3]


def test_emergency_contacts_shared_access_relabel_profiles_and_accuracy_are_unprefixed(
    requests_mock,
):
    """Audited portal resources have straightforward unprefixed typed helpers."""
    subscriptions = PORTAL_API_URL + "/users/12345/subscriptions"
    requests_mock.get(
        subscriptions,
        json={
            "success": True,
            "data": [
                {"id": "normal", "notification_types": 127},
                {
                    "id": "emergency",
                    "notification_types": 1,
                    "emergency_contact": True,
                    "contact_name": "Helper",
                    "alert_info": {"type": "email", "info": "helper@example.com"},
                },
            ],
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
            "success": True,
            "data": [
                {
                    "residents": {"display": "Residents"},
                    "bathrooms": {"display": "Bathrooms"},
                    "indoor": [
                        {"field": "toilet", "display": "Toilet", "default": True}
                    ],
                    "outdoor": [],
                }
            ],
        },
    )
    requests_mock.get(
        PORTAL_API_URL + "/users/12345/devices/device/meters/accuracy",
        json={"success": True, "data": [{"type": "ACCURACY"}]},
    )
    client = FlumeClient(
        PortalAuth("user@example.com", "password", flume_token=token())
    )

    contacts = client.list_emergency_contacts()
    assert contacts[0].contact_name == "Helper"
    assert contacts[0].alert_info.info == "helper@example.com"
    client.create_emergency_contact("location", "Helper", "helper@example.com")
    assert requests_mock.last_request.json() == {
        "contact_name": "Helper",
        "alert_info": {"type": "email", "info": "helper@example.com"},
        "notification_types": 1,
        "emergency_contact": True,
    }
    client.share_location("location", "guest@example.com")
    assert requests_mock.last_request.json() == {"email_address": "guest@example.com"}
    client.update_span_type("device", "span", "IRRIGATION")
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
        lambda client: client.create_location({"name": "Home"}),
        lambda client: client.update_location("location", {"name": "Home"}),
        lambda client: client.update_user({"first_name": "Ada"}),
        lambda client: client.create_location_subscription("location", {}),
        lambda client: client.update_subscription("subscription", {}),
        lambda client: client.delete_subscription("subscription"),
        lambda client: client.grant_location_access("location", {}),
        lambda client: client.revoke_location_access("location", "access"),
        lambda client: client.update_rule_schedules(
            "device", "rule", {"active": False}
        ),
        lambda client: client.delete_integration(
            "device", payload={"type": "SHUTOFF_VALVE"}
        ),
        lambda client: client.update_span_type("device", "span", "OUTDOOR"),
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


@pytest.mark.parametrize("wanted, pages", [(1, 1), (2, 2), (3, 2)])
def test_notification_lookup_stops_at_match(requests_mock, wanted, pages):
    url = PORTAL_API_URL + "/users/12345/notifications"
    requests_mock.get(
        url,
        [
            {
                "json": {
                    "success": True,
                    "data": [{"id": 1}],
                    "pagination": {"next": url + "?offset=1"},
                }
            },
            {"json": {"success": True, "data": [{"id": 2}]}},
        ],
    )
    result = FlumeClient(auth()).get_notification(str(wanted))
    assert (result.id if result is not None else None) == (
        wanted if wanted <= 2 else None
    )
    assert requests_mock.call_count == pages


def test_shutoff_integration_details(requests_mock):
    url = PORTAL_API_URL + "/users/12345/devices/meter/integrations"
    valve = {"id": 1, "info": {"state": "open", "extra": True}}
    requests_mock.get(url, json={"success": True, "data": [valve]})
    result = FlumeClient(auth()).list_shutoff_integrations("meter")[0]
    assert parse_qs(urlsplit(requests_mock.last_request.url).query)["type"] == [
        "SHUTOFF_VALVE"
    ]
    assert result.info.state == "open"
    assert result.to_dict() == valve


def test_api_client_repr_omits_secret():
    client = pyflumeng.ApiClient(name="demo", secret="private-value")
    assert "private-value" not in repr(client)
    assert client.secret == client.to_dict()["secret"] == "private-value"


@pytest.fixture
def portal():
    return FlumeClient(PortalAuth("u", "p", flume_token=token()))


ROOT = PORTAL_API_URL + "/users/12345"


def test_portal_history_and_access(portal, requests_mock):
    requests_mock.get(ROOT + "/notifications", json={"data": []})
    portal.list_notifications(location_id=9)
    qs = requests_mock.last_request.qs
    assert "read" not in qs
    assert qs["sort_field"] == ["created_datetime"] and qs["sort_direction"] == ["desc"]
    requests_mock.delete(ROOT + "/locations/9/access/7", json={"data": []})
    row = pyflumeng.LocationAccess(id=4, user_id=7)
    portal.unshare_location(9, row.user_id)
    requests_mock.patch(ROOT + "/locations/9", json={"data": []})
    portal.update_location(
        9, {"features": {"use_profile_for_disag": True}, "profile": {"residents": 3}}
    )
    assert requests_mock.last_request.json() == {
        "features": {"use_profile_for_disag": True},
        "profile": {"residents": 3},
    }


def test_valve_readback(portal, requests_mock):
    url = ROOT + "/devices/d/integrations/5"
    requests_mock.post(url + "/refresh", json={"data": []})
    valve = {"info": {"state": "open"}}
    requests_mock.get(url, json={"data": [valve]})
    result = portal.refresh_valve("d", 5)
    assert [r.method for r in requests_mock.request_history] == ["POST", "GET"]
    assert result.state == "open" and result.to_dict() == valve
    result.info.state = "close"
    assert result.state == "close"
    assert pyflumeng.Integration(state="open").state == "open"
    assert pyflumeng.Integration().state is None


def test_portal_email_lifecycle(portal, requests_mock):
    url = ROOT + "/subscriptions"
    requests_mock.get(
        url,
        [
            {"json": {"data": rows}}
            for rows in (
                [],
                [{"id": 2, "alert_type": "EMAIL", "notification_types": 65}],
                [{"id": 2, "alert_type": "email", "notification_types": 1}],
            )
        ],
    )
    requests_mock.get(ROOT, json={"data": [{"email_address": "a@example.org"}]})
    requests_mock.post(ROOT + "/locations/9/subscriptions", json={"data": []})
    requests_mock.patch(url + "/2", json={"data": []})
    requests_mock.delete(url + "/2", json={"data": []})
    flag = NotificationPreference.USAGE_ALERT
    assert portal.set_email_preference(9, flag, True) == 5
    assert requests_mock.request_history[0].qs["emergency_contact"] == ["false"]
    assert requests_mock.last_request.json() == {
        "alert_info": {"type": "email", "info": "a@example.org"},
        "notification_types": 5,
    }
    assert portal.set_email_preference(9, flag, False) == 64
    assert requests_mock.last_request.json() == {"notification_types": 64}
    assert portal.set_email_preference(9, flag, False) == 0
    assert requests_mock.last_request.method == "DELETE"


def test_meter_threshold_and_budget():
    assert AccuracyResult(type="ACCURACY").can_check
    assert AccuracyResult().passed is None
    for sign in [-1, 1]:
        assert AccuracyResult(accuracy=sign * 0.15).passed
        assert not AccuracyResult(accuracy=sign * 0.151).passed
    assert pyflumeng.build_budget_payload("Water", BudgetPeriod.DAILY, 200)[
        "thresholds"
    ] == [150]


def test_smart_leak_chart(portal, requests_mock):
    url = ROOT + "/devices/meter"
    requests_mock.get(
        url + "/leaks/active", json={"data": [{"active": True, "leak_id": 6}]}
    )
    window = {
        "since_datetime": "2026-12-01 10:00:00",
        "until_datetime": "2026-12-01 11:00:00",
        "bucket": "MIN",
        "group_multiplier": 3,
        "tz": "America/Los_Angeles",
    }
    event = {
        "id": 6,
        "end_datetime": None,
        "total_gpm": "0.20",
        "total_gallons": "5.200",
        "recent_usage_query": window,
    }
    requests_mock.get(url + "/leaks/6", json={"data": [event]})
    requests_mock.post(
        url + "/query", json={"data": [{"usage_history": [{"value": 0.6}]}]}
    )
    leak = portal.get_active_leak("meter")
    assert leak.active and leak.total_gpm == "0.20" and leak.total_gallons == "5.200"
    assert leak.recent_usage_query.tz == window["tz"]
    assert portal.get_leak_usage(leak)[0].value == 0.6
    query = requests_mock.last_request.json()["queries"][0]
    assert query["types"] == ["all"] and query["group_multiplier"] == 3
    assert "operation" not in query and "tz" not in query
    assert "active" not in leak.to_dict()
    leak.end_datetime = "2026-12-01T12:00:00Z"
    assert not leak.active


def test_historical_leak_never_uses_current_status(portal, requests_mock):
    item = Notification(
        device_id="meter", extra={"advanced_low_flow": True, "leak_id": 17}
    )
    requests_mock.get(
        ROOT + "/devices/meter/leaks/17",
        json={
            "data": [
                {
                    "start_datetime": "2026-12-01T10:00:00-08:00",
                    "end_datetime": "2026-12-01T19:00:00Z",
                }
            ]
        },
    )
    leak = portal.get_notification_leak(item)
    assert not leak.active and leak.duration == timedelta(hours=1)
    assert portal.get_leak_usage(leak) == []
    assert portal.get_notification_leak(Notification()) is None
    assert not pyflumeng.Leak().active
    assert not pyflumeng.Leak(active=False, end_datetime=None).active
    assert requests_mock.call_count == 1


def test_aggregate_response_shapes(portal, requests_mock):
    url = ROOT + "/devices/d/query"
    requests_mock.post(
        url,
        json={
            "data": [
                {
                    "usage_history": {"value": 0},
                    "notification_detail": {"value": 2},
                    "usage_breakdown_total": {"value": 3},
                }
            ]
        },
    )
    start, end = "2026-12-01 00:00:00", "2026-12-01 01:00:00"
    assert (
        portal.get_usage_history("d", start, end, "HR", operation="SUM")[0].value == 0
    )
    alert = Notification(
        device_id="d",
        extra={
            "query": {"bucket": "MIN", "since_datetime": start, "until_datetime": end}
        },
    )
    assert portal.get_notification_usage_detail(alert).average == 2
    requests_mock.get(ROOT + "/devices/d/spans", json={"data": []})
    assert portal.get_usage_breakdown("d", start, end).total_usage == 3


@pytest.mark.parametrize(
    "scale,bucket,period",
    [
        ("hour", "MIN", "PT1H"),
        ("day", "HR", "P1D"),
        ("week", "DAY", "P1W"),
        ("month", "DAY", "P1M"),
        ("year", "MON", "P1Y"),
    ],
)
def test_dashboard_series(portal, requests_mock, scale, bucket, period):
    sample = {
        "value": 100,
        "types": {"outdoor": 30, "shower": 20, "toilet": 15},
        "previous": {"value": 10, "predicted": True, "types": {"outdoor": 0}},
    }
    requests_mock.post(
        ROOT + "/devices/d/query", json={"data": [{"usage_history": [sample]}]}
    )
    current = portal.get_dashboard_usage(
        "d", "2026-12-01 00:00:00", "2026-12-01 01:00:00", scale
    )[0]
    query = requests_mock.last_request.json()["queries"][0]
    assert (query["bucket"], query["previous_period"]) == (bucket, period)
    assert query["types"] == [
        "all",
        "outdoor",
        "indoor",
        "shower",
        "toilet",
        "softener",
        "dish_washer",
        "clothes_washer",
        "pool",
        "reverse_osmosis",
    ]
    assert current.chart_values("indoor", "outdoor") == {"indoor": 70, "outdoor": 30}
    assert current.chart_values("all", "indoor", "shower") == {
        "all": 30,
        "indoor": 50,
        "shower": 20,
    }
    assert current.previous.predicted
    assert current.previous.chart_values("indoor", "outdoor") == {
        "indoor": 10,
        "outdoor": 0,
    }
    assert current.to_dict() == sample


def test_dashboard_profile():
    loc = pyflumeng.Location(
        features={"disaggregation": "ENABLED", "use_profile_for_disag": True},
        profile={
            "indoor": [
                {"field": "water_softener", "value": True},
                {"field": "shower", "value": False},
            ],
            "outdoor": [{"field": "sprinklers", "value": True}],
        },
    )
    assert loc.dashboard_appliances == ["all", "outdoor", "indoor", "softener"]
    for status in ("OFF", "BACKGROUND", "DISABLED"):
        loc.features.disaggregation = status
        assert loc.dashboard_appliances == ["all"]
    assert pyflumeng.UsageSample({"value": 10, "types": {"outdoor": 12}}).chart_values(
        "indoor"
    ) == {"indoor": 0}


@pytest.mark.parametrize(
    "end,expected", [("10:01:00", [2.5, 8.5, 12]), ("10:01:01", [5.5, 12])]
)
def test_event_review(portal, requests_mock, end, expected):
    url = ROOT + "/devices/d/spans"
    rows = [{"datetime": str(i), "value": i} for i in range(13)]
    requests_mock.get(
        url,
        json={
            "data": [
                {
                    "id": "event",
                    "start": "2026-01-01 10:00:00",
                    "end": "2026-01-01 " + end,
                    "data": rows,
                }
            ]
        },
    )
    event = portal.list_spans("d", "2026-01-01 10:00:00", "2026-01-01 11:00:00")[0]
    assert parse_qs(urlsplit(requests_mock.last_request.url).query)["types"] == [
        "OUTDOOR,INDOOR,SHOWER,TOILET,SOFTENER,CLOTHES_WASHER,DISH_WASHER,POOL,REVERSE_OSMOSIS"
    ]
    assert [p.value for p in event.chart_data] == expected
    assert len(event.data) == 13
    label = pyflumeng.SpanType(name="OUTDOOR", can_view=True, can_relabel=False)
    with pytest.raises(ValueError, match="relabeling"):
        portal.update_span_type("d", event.id, label)
    label.can_relabel = True
    requests_mock.patch(url + "/event", json={"data": []})
    portal.update_span_type("d", event.id, label)
    assert requests_mock.last_request.json() == {"type": "OUTDOOR"}


def test_closed_leak_is_still_accessible_from_alert(portal, requests_mock):
    url = ROOT + "/devices/d/leaks/"
    requests_mock.get(url + "active", json={"data": [{"active": True, "leak_id": 0}]})
    requests_mock.get(
        url + "0", json={"data": [{"end_datetime": "2026-12-01T19:00:00Z"}]}
    )
    assert portal.get_active_leak("d") is None
    alert = Notification(device_id="d", extra={"advanced_low_flow": True, "leak_id": 0})
    assert portal.get_notification_leak(alert).active is False
