"""Public API contracts shared by Personal and Portal authentication."""

import json
from collections.abc import MutableMapping
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

import pyflumeng
from pyflumeng import (
    Device,
    FlumeClient,
    FlumeResponseError,
    NotificationUsageDetail,
    PersonalAuth,
    PortalAuth,
    UsageSummary,
)
from pyflumeng.constants import (
    API_BASE_URL,
    PORTAL_API_URL,
    PORTAL_OAUTH_AUTHORIZE_URL,
    PORTAL_OAUTH_TOKEN_URL,
    PORTAL_REDIRECT_URI,
    URL_OAUTH_TOKEN,
)

from .constants import CONST_FLUME_TOKEN


def test_single_canonical_api():
    for name in (
        "FlumeAuth",
        "FlumePortalAuth",
        "FlumeDeviceList",
        "FlumeLeakList",
        "FlumeNotificationList",
        "FlumeUsageAlertList",
    ):
        assert not hasattr(pyflumeng, name)
    for name in ("portal_query", "list_portal_devices", "raw"):
        assert not hasattr(FlumeClient, name)
    assert not hasattr(pyflumeng, "FlumeData")
    assert issubclass(pyflumeng.FlumeHTTPError, FlumeResponseError)


def test_models_are_mutable_mappings():
    device = Device({"id": "sensor", "location": {"name": "Home"}})
    assert isinstance(device, MutableMapping)
    assert len(device) == 2
    assert device == {"id": "sensor", "location": {"name": "Home"}}
    assert list(device) == ["id", "location"]
    assert device["location"].name == "Home"
    assert device.to_dict()["location"] == {"name": "Home"}
    with pytest.raises(KeyError):
        device["missing"]
    device.update({"location": {"name": "Office"}, "new": 3})
    assert device.location.name == "Office"
    del device["location"]
    assert device.location is None
    assert "location" not in device
    del device["new"]
    with pytest.raises(KeyError):
        del device["new"]


def test_fields_named_like_mapping_methods_are_preserved():
    device = Device({"id": 1, "values": [1], "update": "unknown", "to_dict": "api"})
    assert callable(device.values)
    assert device["values"] == [1]
    assert device["update"] == "unknown"
    assert device["to_dict"] == "api"
    assert device.to_dict()["to_dict"] == "api"
    assert dict(device)["values"] == [1]
    del device["values"]
    assert callable(device.values)
    assert "values" not in device
    device["values"] = [Device({"id": 2})]
    device["update"] = Device({"id": 3})
    serialized = device.to_dict()
    assert isinstance(serialized["values"][0], dict)
    assert serialized["values"] == [{"id": 2}]
    assert isinstance(serialized["update"], dict)
    assert serialized["update"] == {"id": 3}
    details = NotificationUsageDetail({"samples": [2.0]})
    assert list(details.values()) == [[2.0]]


def test_model_preserves_server_fields_named_like_properties():
    from pyflumeng import Budget, User

    user = User({"first_name": "Ada", "last_name": "Lovelace", "name": "API name"})
    assert user.name == "Ada Lovelace"
    assert user["name"] == "API name"
    assert user.to_dict()["name"] == "API name"
    user["name"] = "Changed"
    assert user["name"] == "Changed"
    del user["name"]
    assert user.name == "Ada Lovelace"

    budget = Budget({"value": 120, "target": 100})
    assert budget.target == 120
    assert budget["target"] == 100
    assert budget.to_dict() == {"value": 120, "target": 100}


def test_underscore_keys_are_consistent_in_model_mapping():
    device = Device({"id": "sensor", "_meta": {"revision": 2}})
    assert list(device) == ["id", "_meta"]
    assert len(device) == 2
    assert device["_meta"] == {"revision": 2}
    assert device.to_dict() == {"id": "sensor", "_meta": {"revision": 2}}
    device["_meta"] = {"revision": 3}
    device["_present_fields"] = "server value"
    assert len(device) == 3
    assert dict(device) == device.to_dict()
    assert device["_present_fields"] == "server value"
    device.clear()
    assert len(device) == 0
    assert device.to_dict() == {}


def test_devices_include_user_and_location_unless_disabled(requests_mock):
    """Device listings preserve the old API's expanded user and location data."""
    url = API_BASE_URL + "/users/user_id/devices"
    requests_mock.get(
        url,
        json={
            "data": [
                {"id": "device", "user": {"id": "person"}, "location": {"id": "home"}}
            ]
        },
    )
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))

    device = client.list_devices()[0]
    assert device.user.id == "person"
    assert device.location.id == "home"
    params = parse_qs(urlsplit(requests_mock.last_request.url).query)
    assert params["user"] == ["true"]
    assert params["location"] == ["true"]

    client.list_devices(user=False, location=False)
    params = parse_qs(urlsplit(requests_mock.last_request.url).query)
    assert params["user"] == ["false"]
    assert params["location"] == ["false"]


def test_personal_location_and_device_options(requests_mock):
    url = "https://api.flumewater.com/users/user_id"
    requests_mock.get(url + "/devices/sensor", json={"data": [{"id": "sensor"}]})
    requests_mock.patch(url + "/locations/home", json={"data": []})
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))
    client.get_device("sensor", user=True, location=False, list_shared=True)
    assert parse_qs(urlsplit(requests_mock.last_request.url).query) == {
        "user": ["true"],
        "location": ["false"],
        "list_shared": ["true"],
    }
    client.update_location("home", {"away_mode": False})
    assert requests_mock.last_request.json() == {"away_mode": False}
    assert pyflumeng.NotificationPreference.HEARTBEAT == 8


def test_personal_notification_and_usage_filters(requests_mock):
    url = API_BASE_URL + "/users/user_id/"
    for resource in ("notifications", "usage-alerts"):
        requests_mock.get(url + resource, json={"data": [{"id": 7}]})
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))
    client.list_notifications()
    assert requests_mock.last_request.qs["read"] == ["false"]
    client.list_notifications(read=True)
    assert requests_mock.last_request.qs["read"] == ["true"]
    client.list_notifications(read=None)
    assert "read" not in requests_mock.last_request.qs
    client.list_usage_alerts(flume_leak=True, sort_direction="DESC")
    params = parse_qs(urlsplit(requests_mock.last_request.url).query)
    assert params["flume_leak"] == ["true"]
    assert params["sort_direction"] == ["DESC"]
    assert "read" not in params


def test_long_sums_split_without_losing_or_double_counting_data(requests_mock):
    url = API_BASE_URL + "/users/user_id/devices/device"
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))
    requests_mock.get(url + "/spans", json={"data": []})

    def respond(request, context):
        queries = request.json()["queries"]
        parts = [
            q
            for q in queries
            if q["request_id"].startswith(("current_interval", "usage_breakdown_total"))
        ]
        assert [q.get("group_multiplier", 1) for q in parts] == [100, 100, 1]
        assert all(
            a["until_datetime"] == b["since_datetime"] for a, b in zip(parts, parts[1:])
        )
        return {
            "data": [{q["request_id"]: [{"value": i}] for i, q in enumerate(parts, 1)}]
        }

    requests_mock.post(url + "/query", json=respond)
    assert (
        client.get_usage_summary(
            "device", "UTC", scan_interval=timedelta(days=201)
        ).current_interval
        == 6
    )
    assert (
        client.get_usage_breakdown(
            "device", "2026-01-01 00:00:00", "2026-07-21 00:00:00"
        ).total_usage
        == 6
    )
    requests_mock.post(
        url + "/query", json={"data": [{"current_interval": [{"value": 8}]}]}
    )
    assert (
        client.get_usage_summary(
            "device", "UTC", scan_interval=timedelta(days=201)
        ).current_interval
        is None
    )


def test_open_ended_history_uses_server_time(requests_mock):
    url = API_BASE_URL + "/users/user_id/devices/device/query"
    requests_mock.post(url, json={"data": []})
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))
    client.get_usage_history("device", "2026-01-01 00:00:00", None, "DAY")
    assert "until_datetime" not in requests_mock.last_request.json()["queries"][0]


@pytest.mark.parametrize("portal", [False, True])
def test_usage_summary_uses_pyflume_windows_in_one_query(
    requests_mock, monkeypatch, portal
):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 6, 23, 37, 42, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr("pyflumeng.client.datetime", FixedDatetime)
    url = (
        PORTAL_API_URL if portal else API_BASE_URL
    ) + "/users/user_id/devices/device/query"

    recorded = json.loads((Path(__file__).parent / "fixtures/query.json").read_text())
    requests_mock.post(url, json=recorded)
    auth = (
        PortalAuth("u", "p", flume_token=CONST_FLUME_TOKEN)
        if portal
        else PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN)
    )
    client = FlumeClient(auth)
    result = client.get_usage_summary(
        "device", "America/Los_Angeles", scan_interval=timedelta(minutes=15)
    )

    expected = {
        "current_interval": ("MIN", "2026-12-06 15:22:00"),
        "today": ("DAY", "2026-12-06 00:00:00"),
        "week_to_date": ("DAY", "2026-11-30 00:00:00"),
        "month_to_date": ("MON", "2026-12-01 00:00:00"),
        "last_60_min": ("MIN", "2026-12-06 14:37:00"),
        "last_24_hrs": ("HR", "2026-12-05 15:37:00"),
        "last_30_days": ("DAY", "2026-11-06 15:37:00"),
    }
    queries = requests_mock.last_request.json()["queries"]
    assert requests_mock.call_count == 1
    assert len(queries) == len(expected)
    assert {
        q["request_id"]: (q["bucket"], q["since_datetime"]) for q in queries
    } == expected
    assert all(
        q["until_datetime"] == "2026-12-06 15:37:00" and q["units"] == "GALLONS"
        for q in queries
    )
    assert all(q.get("operation") == "SUM" for q in queries if q["bucket"] != "MON")
    assert "operation" not in queries[3]
    assert isinstance(result, UsageSummary)
    assert result.to_dict() == {
        name: samples[0]["value"] for name, samples in recorded["data"][0].items()
    }
    assert result.today == 56.6763912
    assert result.week_to_date == 1406.07065872


def test_usage_summary_discovers_shared_device_timezone(requests_mock, monkeypatch):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 6, 23, 37, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr("pyflumeng.client.datetime", FixedDatetime)
    devices = json.loads((Path(__file__).parent / "fixtures/devices.json").read_text())
    sensor_id = devices["data"][0]["id"]
    # Shared meters are only returned when explicitly requested.
    requests_mock.get(API_BASE_URL + "/users/user_id/devices", json={"data": []})
    requests_mock.get(
        API_BASE_URL + "/users/user_id/devices?list_shared=true", json=devices
    )
    requests_mock.post(
        API_BASE_URL + f"/users/user_id/devices/{sensor_id}/query",
        json={"data": [{"today": [{"value": 12.5}]}]},
    )
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))

    summary = client.get_usage_summary(sensor_id)

    assert summary.today == 12.5
    assert requests_mock.call_count == 2
    assert requests_mock.request_history[0].qs["type"] == ["2"]
    assert (
        requests_mock.request_history[1].json()["queries"][1]["until_datetime"]
        == "2026-12-06 15:37:00"
    )


@pytest.mark.parametrize(
    ("now_utc", "expected_start"),
    [
        (datetime(2026, 3, 8, 11, 30, tzinfo=timezone.utc), "2026-03-07 03:30:00"),
        (datetime(2026, 11, 1, 12, 30, tzinfo=timezone.utc), "2026-10-31 05:30:00"),
    ],
)
def test_usage_summary_rolling_day_is_24_elapsed_hours(
    requests_mock, monkeypatch, now_utc, expected_start
):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now_utc.astimezone(tz)

    monkeypatch.setattr("pyflumeng.client.datetime", FixedDatetime)
    requests_mock.post(
        API_BASE_URL + "/users/user_id/devices/device/query",
        json={"data": [{}]},
    )
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))

    client.get_usage_summary("device", "America/Los_Angeles")

    windows = {
        query["request_id"]: query
        for query in requests_mock.last_request.json()["queries"]
    }
    assert windows["last_24_hrs"]["since_datetime"] == expected_start


def test_usage_summary_handles_empty_and_multiple_samples(requests_mock, monkeypatch):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2027, 1, 1, 0, 2, 34, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr("pyflumeng.client.datetime", FixedDatetime)
    requests_mock.post(
        API_BASE_URL + "/users/user_id/devices/device/query",
        json={
            "data": [
                {
                    "current_interval": [{"value": 0.0}],
                    "today": [],
                    "last_30_days": [{"value": 1.0}, {"value": 2.0}],
                }
            ]
        },
    )
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))
    result = client.get_usage_summary("device", "UTC")

    assert result.current_interval == 0.0
    assert result.today is None
    assert result.week_to_date is None
    assert result.last_30_days is None
    assert len(result.to_dict()) == 7
    queries = requests_mock.last_request.json()["queries"]
    assert queries[0]["since_datetime"] == "2026-12-31 23:57:00"
    assert queries[1]["since_datetime"] == "2027-01-01 00:00:00"
    assert queries[2]["since_datetime"] == "2026-12-28 00:00:00"
    assert queries[3]["since_datetime"] == "2027-01-01 00:00:00"


@pytest.mark.parametrize(
    ("instant", "unavailable"),
    [
        (
            datetime(2026, 11, 1, 9, 2, tzinfo=timezone.utc),
            {"current_interval", "last_60_min"},
        ),
        (datetime(2026, 11, 1, 9, 30, tzinfo=timezone.utc), {"last_60_min"}),
        (
            datetime(2026, 12, 7, 8, 0, 15, tzinfo=timezone.utc),
            {"today", "week_to_date"},
        ),
    ],
)
def test_summary_omits_empty_or_reversed_windows(
    requests_mock, monkeypatch, instant, unavailable
):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz)

    def respond(request, context):
        queries = request.json()["queries"]
        assert all(q["since_datetime"] < q["until_datetime"] for q in queries)
        assert {q["request_id"] for q in queries} == set(
            UsageSummary.defaults
        ) - unavailable
        return {"data": [{q["request_id"]: [{"value": 2}] for q in queries}]}

    monkeypatch.setattr("pyflumeng.client.datetime", FixedDatetime)
    requests_mock.post(
        API_BASE_URL + "/users/user_id/devices/device/query", json=respond
    )
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))
    summary = client.get_usage_summary("device", "America/Los_Angeles")
    assert summary.to_dict() == {
        key: None if key in unavailable else 2 for key in UsageSummary.defaults
    }


@pytest.mark.parametrize(
    "minutes, expected", [(1440, 1), (1441, 2), (2880, 2), (43200, 30)]
)
def test_summary_groups_long_minute_windows(requests_mock, minutes, expected):
    requests_mock.post(
        API_BASE_URL + "/users/user_id/devices/device/query",
        json={"data": [{"current_interval": [{"value": 12.5}]}]},
    )
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))
    summary = client.get_usage_summary(
        "device", "UTC", scan_interval=timedelta(minutes=minutes)
    )
    assert summary.current_interval == 12.5
    queries = {q["request_id"]: q for q in requests_mock.last_request.json()["queries"]}
    current = queries.pop("current_interval")
    assert current["bucket"] == "MIN"
    assert current["operation"] == "SUM"
    assert current.get("group_multiplier", 1) == expected
    assert all("group_multiplier" not in q for q in queries.values())


@pytest.mark.parametrize("seconds", [-60, 0, 30, 90])
def test_summary_requires_whole_minutes(requests_mock, seconds):
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))
    with pytest.raises(ValueError, match="scan_interval"):
        client.get_usage_summary("device", scan_interval=timedelta(seconds=seconds))
    assert requests_mock.call_count == 0


def test_all_active_leaks_are_returned(requests_mock):
    requests_mock.get(
        API_BASE_URL + "/users/user_id/devices/device/leaks/active",
        json={"data": [{"id": 1}, {"id": 2}]},
    )
    auth = PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN)
    assert [leak.id for leak in FlumeClient(auth).list_leaks("device")] == [1, 2]
    params = parse_qs(urlsplit(requests_mock.last_request.url).query)
    assert "read" not in params
    assert params["sort_direction"] == ["ASC"]


def test_get_leak_returns_current_status_without_an_event_id(requests_mock):
    url = API_BASE_URL + "/users/user_id/devices/device/leaks/active"
    requests_mock.get(url, json={"data": [{"active": False, "suppressed": False}]})
    auth = PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN)

    leak = FlumeClient(auth).get_leak("device")

    assert leak is not None
    assert leak.active is False
    assert leak.id is None
    assert (
        requests_mock.last_request.path == "/users/user_id/devices/device/leaks/active"
    )


def test_leaks_support_filters_and_pagination(requests_mock):
    """The leak collection supports API filters without losing subsequent pages."""
    url = API_BASE_URL + "/users/user_id/devices/device/leaks/active"
    next_url = url + "?offset=1"
    requests_mock.get(
        url,
        json={
            "data": [{"id": 1}],
            "pagination": {
                "next": "/users/user_id/devices/device/leaks/active?offset=1"
            },
        },
    )
    requests_mock.get(next_url, json={"data": [{"id": 2}]})
    auth = PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN)

    leaks = FlumeClient(auth).list_leaks("device", read=False, sort_direction="DESC")

    assert [leak.id for leak in leaks] == [1, 2]
    params = parse_qs(urlsplit(requests_mock.request_history[0].url).query)
    assert params["read"] == ["false"]
    assert params["sort_direction"] == ["DESC"]
    next_params = parse_qs(urlsplit(requests_mock.request_history[1].url).query)
    assert next_params["offset"] == ["1"]
    assert next_params["read"] == ["false"]
    assert next_params["sort_direction"] == ["DESC"]
    assert next_params["limit"] == ["2000"]


@pytest.mark.parametrize(
    "payload", [{}, {"data": []}, {"data": [{}]}, {"data": ["bad"]}, []]
)
def test_personal_auth_malformed_response_is_typed(requests_mock, payload):
    requests_mock.post(URL_OAUTH_TOKEN, json=payload)
    with pytest.raises(FlumeResponseError):
        PersonalAuth("u", "p", "client", "secret")


@pytest.mark.parametrize("payload", [{}, {"data": []}, {"data": [{}]}, []])
def test_portal_refresh_malformed_response_is_typed(requests_mock, payload):
    requests_mock.post(PORTAL_OAUTH_TOKEN_URL, json=payload)
    auth = PortalAuth("u", "p", flume_token=CONST_FLUME_TOKEN)
    with pytest.raises(FlumeResponseError):
        auth.refresh_token()


def test_portal_callback_on_login_and_refresh(requests_mock):
    changed = []
    requests_mock.get(PORTAL_API_URL + "/account/login", text="<form />")

    def authorize(request, context):
        state = parse_qs(request.text)["state"][0]
        context.status_code = 302
        context.headers["Location"] = f"{PORTAL_REDIRECT_URI}?code=test&state={state}"
        return ""

    requests_mock.post(PORTAL_OAUTH_AUTHORIZE_URL, text=authorize)
    first = dict(CONST_FLUME_TOKEN, refresh_token="first")
    second = dict(CONST_FLUME_TOKEN, refresh_token="second")
    requests_mock.post(
        PORTAL_OAUTH_TOKEN_URL,
        [{"json": {"data": [first]}}, {"json": {"data": [second]}}],
    )
    auth = PortalAuth("u", "p", on_token_change=changed.append)
    assert changed == [first]
    auth.refresh_token()
    assert changed == [first, second]


def test_portal_callback_retries_failed_persistence(requests_mock):
    calls = []

    def persist(token):
        calls.append(token)
        if len(calls) == 1:
            raise OSError("save failed")

    rotated = dict(CONST_FLUME_TOKEN, refresh_token="rotated")
    requests_mock.post(PORTAL_OAUTH_TOKEN_URL, json={"data": [rotated]})
    auth = PortalAuth("u", "p", flume_token=CONST_FLUME_TOKEN, on_token_change=persist)
    with pytest.raises(OSError, match="save failed"):
        auth.refresh_token()
    assert auth.token == rotated
    auth.ensure_valid()
    assert calls == [rotated, rotated]


def test_portal_refresh_persists_pending_token_before_rotating_again(requests_mock):
    calls = []

    def persist(token):
        calls.append(token)
        if len(calls) == 1:
            raise OSError("save failed")

    rotated = dict(CONST_FLUME_TOKEN, refresh_token="rotated")
    next_token = dict(CONST_FLUME_TOKEN, refresh_token="next")
    requests_mock.post(
        PORTAL_OAUTH_TOKEN_URL,
        [{"json": {"data": [rotated]}}, {"json": {"data": [next_token]}}],
    )
    auth = PortalAuth("u", "p", flume_token=CONST_FLUME_TOKEN, on_token_change=persist)
    with pytest.raises(OSError, match="save failed"):
        auth.refresh_token()
    assert len(requests_mock.request_history) == 1

    auth.refresh_token()
    assert calls == [rotated, rotated, next_token]
    assert len(requests_mock.request_history) == 2
    assert "refresh_token=rotated" in requests_mock.last_request.text


def test_custom_request_headers_do_not_override_bearer_token(requests_mock):
    requests_mock.get(API_BASE_URL + "/users/user_id", json={"data": []})
    auth = PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN)
    FlumeClient(auth).request(
        "GET", "/users/user_id", headers={"X-Trace": "tag", "Authorization": "stale"}
    )
    assert requests_mock.last_request.headers["X-Trace"] == "tag"
    assert (
        requests_mock.last_request.headers["Authorization"]
        == auth.authorization_header["authorization"]
    )


@pytest.mark.parametrize("prefix", ["http", "status"])
def test_response_status_aliases_preserve_wire_fields(prefix):
    payload = {f"{prefix}_code": 200, f"{prefix}_message": "OK"}
    response = pyflumeng.FlumeResponse(payload)
    assert response.http_code == response.status_code == 200
    assert response.http_message == response.status_message == "OK"
    assert response["http_code"] == response["status_code"] == 200
    assert response.to_dict() == payload
    response[f"{prefix}_code"] = 201
    assert response.http_code == response.status_code == 201
    del response[f"{prefix}_code"]
    assert response.http_code is response.status_code is None
    assert response.get("status_code") is None


def test_personal_resource_shapes():
    target = "user@example.com"
    assert pyflumeng.Subscription(alert_info=target).alert_info == target
    alert = pyflumeng.UsageAlert(query={"device_id": ["meter"]})
    assert alert.query.device_id == ["meter"]
    assert pyflumeng.UsageAlertQuery().device_id == []


@pytest.mark.parametrize(
    ("units", "bucket", "average", "gpm"),
    [
        ("liters", "MIN", 3.785411784, 1.0),
        ("CUBIC_FEET", "MIN", 1.0, 7.48051948),
        ("CUBIC_METERS", "MIN", 1.0, 264.17205236),
        ("GALLONS", "HR", 60.0, None),
        ("GALLONS", "MIN", None, None),
    ],
)
def test_notification_average_units(requests_mock, units, bucket, average, gpm):
    client = FlumeClient(
        PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    )
    rows = [] if average is None else [{"value": average}]
    requests_mock.post(
        f"{API_BASE_URL}/users/user_id/devices/meter/query",
        json={"data": [{"notification_detail": rows}]},
    )
    item = pyflumeng.Notification(
        device_id="meter",
        extra={
            "query": {
                "bucket": bucket,
                "since_datetime": "2026-12-01 00:00:00",
                "until_datetime": "2026-12-01 01:00:00",
            }
        },
    )
    detail = client.get_notification_usage_detail(item, units)
    assert detail.units == units.upper()
    assert detail.average == average
    if gpm is None:
        assert detail.average_gpm is None
    else:
        assert detail.average_gpm == pytest.approx(gpm)


@pytest.mark.parametrize("bad_row", ["bad", None, 42])
def test_malformed_records_do_not_produce_partial_results(requests_mock, bad_row):
    client = FlumeClient(PersonalAuth("u", "p", "id", "secret", CONST_FLUME_TOKEN))
    url = f"{API_BASE_URL}/users/user_id/devices"
    requests_mock.get(url, json={"data": [{"id": "meter"}, bad_row]})
    with pytest.raises(FlumeResponseError):
        client.list_devices()

    requests_mock.post(
        f"{url}/meter/query",
        json={"data": [{"usage_history": [{"value": 3}, bad_row]}]},
    )
    with pytest.raises(FlumeResponseError):
        client.get_usage_history("meter", "2026-12-01 00:00:00", None, "DAY")


@pytest.mark.parametrize(
    ("device_id", "ids", "expected"),
    [
        (None, ["meter"], "meter"),
        ("main", ["meter"], "main"),
        (None, [], None),
        (None, ["a", "b"], None),
        (None, "x", None),
        (None, [None], None),
    ],
)
def test_notification_device_selection(requests_mock, device_id, ids, expected):
    client = FlumeClient(PersonalAuth("u", "p", "id", "secret", CONST_FLUME_TOKEN))
    item = pyflumeng.Notification(
        device_id=device_id,
        extra={
            "query": {
                "device_id": ids,
                "bucket": "MIN",
                "since_datetime": "2026-12-01 00:00:00",
                "until_datetime": "2026-12-01 01:00:00",
            }
        },
    )
    if expected is None:
        assert client.get_notification_usage_detail(item) is None
        assert not requests_mock.called
        return
    requests_mock.post(
        f"{API_BASE_URL}/users/user_id/devices/{expected}/query",
        json={"data": [{"notification_detail": [{"value": 1}]}]},
    )
    assert client.get_notification_usage_detail(item).device_id == expected


@pytest.mark.parametrize("zone", [None, "", "Invalid/Zone"])
def test_usage_summary_invalid_timezone(requests_mock, zone):
    requests_mock.get(API_BASE_URL + "/users/user_id/devices", json={"data": []})
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))
    with pytest.raises(FlumeResponseError, match="timezone"):
        client.get_usage_summary("device", zone)


@pytest.mark.parametrize(
    "header, delay",
    [("600", 600), ("bad", None), ("0", None), ("Wed, 21 Oct 2015 07:28:00 GMT", None)],
)
def test_retry_after_seconds(requests_mock, header, delay):
    requests_mock.get(
        API_BASE_URL + "/users/user_id/devices",
        status_code=429,
        headers={"Retry-After": header},
    )
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))
    with pytest.raises(pyflumeng.FlumeRateLimitError) as caught:
        client.list_devices()
    assert caught.value.retry_after_seconds == delay


@pytest.mark.parametrize("asctime", [False, True])
def test_retry_after_future_date(requests_mock, asctime):
    deadline = datetime.now(timezone.utc) + timedelta(minutes=10)
    requests_mock.get(
        API_BASE_URL + "/users/user_id/devices",
        status_code=429,
        headers={
            "Retry-After": (
                deadline.ctime() if asctime else format_datetime(deadline, usegmt=True)
            )
        },
    )
    client = FlumeClient(PersonalAuth("u", "p", "client", "secret", CONST_FLUME_TOKEN))
    with pytest.raises(pyflumeng.FlumeRateLimitError) as caught:
        client.list_devices()
    assert caught.value.retry_after_seconds == pytest.approx(600, abs=2)
