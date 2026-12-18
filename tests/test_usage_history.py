"""Typed device-usage history from Flume's documented query endpoint."""

import pytest

from pyflumeng import FlumeClient, PersonalAuth, PortalAuth, UsageSample
from pyflumeng.constants import API_BASE_URL, PORTAL_API_URL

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
                "types": ["all", "irrigation"] if portal else ["ALL", "IRRIGATION"],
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
