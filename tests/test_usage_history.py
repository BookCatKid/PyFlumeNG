"""Typed device-usage history from Flume's documented query endpoint."""

from datetime import datetime, timedelta

import pytest
from zoneinfo import ZoneInfo

from pyflumeng import FlumeClient, PersonalAuth, PortalAuth, UsageSample
from pyflumeng.constants import API_BASE_URL, PORTAL_API_URL
from pyflumeng.errors import FlumeHTTPError, FlumeResponseError

from .constants import CONST_FLUME_TOKEN


@pytest.mark.parametrize("portal", [False, True])
def test_usage_history_groups_samples_and_appliance_types(requests_mock, portal):
    auth = (
        PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
        if portal
        else PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    )
    url = f"{PORTAL_API_URL if portal else API_BASE_URL}/users/user_id/devices/meter/query"
    requests_mock.post(
        url,
        json={
            "data": [
                {
                    "usage_history": [
                        {
                            "datetime": "2026-12-01 00:00:00",
                            "value": 12.5,
                            "types": {"IRRIGATION": 8.0},
                            "predicted": True,
                            "future_field": "kept",
                        }
                    ]
                }
            ]
        },
    )
    samples = FlumeClient(auth).get_usage_history(
        "meter",
        "2026-12-01 00:00:00",
        "2026-12-02 00:00:00",
        "MIN",
        group_multiplier=30,
        types=("ALL", "IRRIGATION"),
        sort_direction="DESC",
    )

    assert len(samples) == 1
    assert isinstance(samples[0], UsageSample)
    assert samples[0].value == 12.5
    assert samples[0].types == {"IRRIGATION": 8.0}
    assert samples[0].to_dict()["future_field"] == "kept"
    assert requests_mock.last_request.json() == {
        "queries": [
            {
                "request_id": "usage_history",
                "since_datetime": "2026-12-01 00:00:00",
                "until_datetime": "2026-12-02 00:00:00",
                "bucket": "MIN",
                "group_multiplier": 30,
                "units": "GALLONS",
                "sort_direction": "DESC",
                "types": ["ALL", "IRRIGATION"],
            }
        ]
    }


def test_usage_history_supports_aggregate_and_empty_results(requests_mock):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/user_id/devices/meter/query"
    requests_mock.post(
        url,
        [
            {"json": {"data": [{"usage_history": [{"value": 25.0}]}]}},
            {"json": {"data": [{"usage_history": []}]}},
        ],
    )
    client = FlumeClient(auth)
    arguments = ("meter", "2026-12-01 00:00:00", "2026-12-02 00:00:00", "DAY")
    samples = client.get_usage_history(*arguments, operation="SUM")

    assert len(samples) == 1
    assert samples[0].datetime is None
    assert samples[0].value == 25.0
    assert requests_mock.last_request.json()["queries"][0]["operation"] == "SUM"
    assert "types" not in requests_mock.last_request.json()["queries"][0]
    assert client.get_usage_history(*arguments) == []


def test_usage_history_normalizes_single_appliance_and_query_options(requests_mock):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/user_id/devices/meter/query"
    requests_mock.post(
        url, json={"data": [{"usage_history": [{"types": {"IRRIGATION": 2.5}}]}]}
    )

    samples = FlumeClient(auth).get_usage_history(
        "meter",
        "2026-12-01 00:00:00",
        "2026-12-02 00:00:00",
        "min",
        types="irrigation",
        units="gallons",
        operation="sum",
        sort_direction="desc",
    )
    assert samples[0].value is None
    assert samples[0].types == {"IRRIGATION": 2.5}
    query = requests_mock.last_request.json()["queries"][0]
    assert query["types"] == ["IRRIGATION"]
    assert query["units"] == "GALLONS"
    assert query["bucket"] == "MIN"
    assert query["operation"] == "SUM"
    assert query["sort_direction"] == "DESC"


@pytest.mark.parametrize(
    "direction,expected",
    [
        ("ASC", ["2026-12-01 00:00:00", "2026-12-01 06:00:00"]),
        ("DESC", ["2026-12-01 06:00:00", "2026-12-01 00:00:00"]),
    ],
)
def test_usage_history_orders_samples_when_api_ignores_sort(
    requests_mock, direction, expected
):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/user_id/devices/meter/query"
    requests_mock.post(
        url,
        json={
            "data": [
                {
                    "usage_history": [
                        {"datetime": "2026-12-01 00:00:00", "value": 1.0},
                        {"datetime": "2026-12-01 06:00:00", "value": 2.0},
                    ]
                }
            ]
        },
    )
    samples = FlumeClient(auth).get_usage_history(
        "meter",
        "2026-12-01 00:00:00",
        "2026-12-02 00:00:00",
        "HR",
        sort_direction=direction,
    )
    assert [sample.datetime for sample in samples] == expected


@pytest.mark.parametrize(
    "days,multiplier,expected_lengths",
    [
        (100, 1, [100]),
        (101, 1, [100, 1]),
        (200, 2, [100]),
        (201, 2, [100, 1]),
        (401, 4, [91, 10]),
        (1001, 1, [100] * 10 + [1]),
    ],
)
def test_day_history_splits_server_limits(
    requests_mock, days, multiplier, expected_lengths
):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/user_id/devices/meter/query"
    start = datetime.fromisoformat("2023-01-01 00:00:00")
    end = start + timedelta(days=days)
    lengths = []

    def respond(request, context):
        queries = request.json()["queries"]
        assert len(queries) <= 10
        data = {}
        for query in queries:
            since = datetime.fromisoformat(query["since_datetime"])
            until = datetime.fromisoformat(query["until_datetime"])
            assert query["group_multiplier"] == multiplier
            assert query["sort_direction"] == "DESC"
            assert query["types"] == ["ALL", "IRRIGATION"]
            assert until - since <= timedelta(days=365)
            timestamps = []
            while since < until:
                timestamps.append(since.isoformat(" "))
                since += timedelta(days=multiplier)
            assert len(timestamps) <= 100
            lengths.append(len(timestamps))
            data[query["request_id"]] = [
                {
                    "datetime": ts,
                    "value": 1.0,
                    "types": {"IRRIGATION": 0.5},
                    "predicted": False,
                }
                for ts in reversed(timestamps)
            ]
        return {"data": [data]}

    requests_mock.post(url, json=respond)
    result = FlumeClient(auth).get_usage_history(
        "meter",
        start.isoformat(" "),
        end.isoformat(" "),
        "DAY",
        group_multiplier=multiplier,
        types=("ALL", "IRRIGATION"),
        sort_direction="DESC",
    )
    assert lengths == expected_lengths
    assert [sample.datetime for sample in result] == [
        (start + timedelta(days=offset)).isoformat(" ")
        for offset in reversed(range(0, days, multiplier))
    ]
    assert all(sample.types == {"IRRIGATION": 0.5} for sample in result)
    assert requests_mock.call_count == ((len(expected_lengths) + 9) // 10)


def test_partial_day_history_splits_at_midnight(requests_mock):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    start = datetime.fromisoformat("2026-09-14 08:30:00")
    end = datetime.fromisoformat("2026-12-24 10:00:00")
    expected_boundary = "2026-12-23 00:00:00"

    def respond(request, context):
        first, second = request.json()["queries"]
        assert first["since_datetime"] == start.isoformat(" ")
        assert first["until_datetime"] == second["since_datetime"] == expected_boundary
        assert second["until_datetime"] == end.isoformat(" ")
        return {
            "data": [
                {
                    first["request_id"]: [
                        {"datetime": "2026-12-22 00:00:00", "value": 1}
                    ],
                    second["request_id"]: [
                        {"datetime": "2026-12-23 00:00:00", "value": 2}
                    ],
                }
            ]
        }

    requests_mock.post(
        f"{API_BASE_URL}/users/user_id/devices/meter/query", json=respond
    )
    data = FlumeClient(auth).get_usage_history(
        "meter", start.isoformat(" "), end.isoformat(" "), "DAY"
    )
    assert [sample.datetime for sample in data] == [
        "2026-12-22 00:00:00",
        "2026-12-23 00:00:00",
    ]


def test_day_history_rejects_missing_chunk(requests_mock):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)

    def respond(request, context):
        first, _ = request.json()["queries"]
        return {"data": [{first["request_id"]: []}]}

    requests_mock.post(
        f"{API_BASE_URL}/users/user_id/devices/meter/query", json=respond
    )
    with pytest.raises(FlumeResponseError, match="Incomplete usage history"):
        FlumeClient(auth).get_usage_history(
            "meter", "2026-01-01 00:00:00", "2026-06-01 00:00:00", "DAY"
        )


@pytest.mark.parametrize("operation", ["SUM", "AVG", "MIN", "MAX", "CNT"])
def test_day_history_does_not_merge_server_aggregates(requests_mock, operation):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    requests_mock.post(
        f"{API_BASE_URL}/users/user_id/devices/meter/query",
        status_code=400,
        json={
            "success": False,
            "code": 94,
            "detailed": ["Can only query 100 data points for a DAY query"],
        },
    )
    with pytest.raises(FlumeHTTPError):
        FlumeClient(auth).get_usage_history(
            "meter",
            "2026-01-01 00:00:00",
            "2026-06-01 00:00:00",
            "DAY",
            operation=operation,
        )
    assert requests_mock.call_count == 1
    assert len(requests_mock.last_request.json()["queries"]) == 1


@pytest.mark.parametrize(
    "detail",
    [
        "Can only query 100 data points for a DAY query",
        "Can only query one year of data",
    ],
)
def test_open_ended_day_history_uses_device_timezone_on_limit(requests_mock, detail):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    now = datetime.now(ZoneInfo("America/Los_Angeles")).replace(tzinfo=None)
    start = (now - timedelta(days=101)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    url = f"{API_BASE_URL}/users/user_id/devices/meter/query"

    def respond(request, context):
        queries = request.json()["queries"]
        assert len(queries) == 2
        assert queries[0]["since_datetime"] == start.isoformat(" ")
        assert queries[0]["until_datetime"] == queries[1]["since_datetime"]
        assert datetime.fromisoformat(queries[1]["until_datetime"]) >= now.replace(
            microsecond=0
        )
        return {"data": [{q["request_id"]: [] for q in queries}]}

    requests_mock.post(
        url,
        [
            {
                "status_code": 400,
                "json": {"success": False, "code": 94, "detailed": [detail]},
            },
            {"json": respond},
        ],
    )
    requests_mock.get(
        f"{API_BASE_URL}/users/user_id/devices/meter",
        json={"data": [{"id": "meter", "location": {"tz": "America/Los_Angeles"}}]},
    )
    assert (
        FlumeClient(auth).get_usage_history("meter", start.isoformat(" "), None, "DAY")
        == []
    )
    assert requests_mock.call_count == 3
    assert "until_datetime" not in requests_mock.request_history[0].json()["queries"][0]
    assert requests_mock.request_history[1].qs == {"location": ["true"]}


def test_open_ended_day_history_other_error_not_retried(requests_mock):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    requests_mock.post(
        f"{API_BASE_URL}/users/user_id/devices/meter/query",
        status_code=400,
        json={"success": False, "code": 94, "detailed": ["Invalid date"]},
    )
    with pytest.raises(FlumeHTTPError):
        FlumeClient(auth).get_usage_history("meter", "invalid", None, "DAY")
    assert requests_mock.call_count == 1
