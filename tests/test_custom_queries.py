"""Custom FlumeData queries preserve their samples and respect API batching."""

from copy import deepcopy

import pytest
from requests import Session

from pyflumeng import FlumeAuth, FlumeData, FlumePortalAuth
from pyflumeng.constants import API_BASE_URL, PORTAL_API_URL

from .constants import CONST_FLUME_TOKEN


@pytest.mark.parametrize("portal", [False, True])
def test_custom_queries_are_batched_without_losing_results(requests_mock, portal):
    auth = (
        FlumePortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
        if portal
        else FlumeAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    )
    base_url = PORTAL_API_URL if portal else API_BASE_URL
    url = f"{base_url}/users/{auth.user_id}/devices/meter/query"
    calls = []

    def respond(request, context):
        queries = request.json()["queries"]
        assert len(queries) <= 10
        calls.append(queries)
        return {
            "success": True,
            "data": [
                {
                    query["request_id"]: [
                        {"value": float(query["request_id"].split("_")[-1])}
                    ]
                    for query in queries
                }
            ],
        }

    requests_mock.post(url, json=respond)
    payload = {"queries": [{"request_id": f"sample_{index}"} for index in range(11)]}
    original = deepcopy(payload)
    data = FlumeData(
        auth,
        "meter",
        "UTC",
        query_payload=payload,
        http_session=Session(),
        update_on_init=False,
    )

    data.update_force()

    assert [len(queries) for queries in calls] == [10, 1]
    assert data.values == {f"sample_{i}": float(i) for i in range(11)}
    assert data.samples["sample_10"] == [{"value": 10.0}]
    assert payload == original


def test_custom_query_exposes_all_samples_without_changing_scalar_values(requests_mock):
    auth = FlumeAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/{auth.user_id}/devices/meter/query"
    samples = [
        {"datetime": "2026-12-01 00:00:00", "value": 1.5},
        {"datetime": "2026-12-01 00:01:00", "value": 2.0},
    ]
    requests_mock.post(
        url,
        json={
            "success": True,
            "data": [
                {
                    "series": samples,
                    "empty": [],
                    "single": [{"value": 5.0}],
                }
            ],
        },
    )
    data = FlumeData(
        auth,
        "meter",
        "UTC",
        query_payload={
            "queries": [
                {"request_id": "series"},
                {"request_id": "empty"},
                {"request_id": "single"},
            ]
        },
        update_on_init=False,
    )

    data.update_force()

    assert data.samples == {
        "series": samples,
        "empty": [],
        "single": [{"value": 5.0}],
    }
    assert data.values == {"series": None, "empty": None, "single": 5.0}


def test_invalid_sample_does_not_publish_partial_results(requests_mock):
    auth = FlumeAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/{auth.user_id}/devices/meter/query"
    requests_mock.post(
        url,
        [
            {"json": {"data": [{"sample": [{"value": 4.5}]}]}},
            {"json": {"data": [{"sample": [{"datetime": "2026-12-01 00:00:00"}]}]}},
        ],
    )
    data = FlumeData(
        auth,
        "meter",
        "UTC",
        query_payload={"queries": [{"request_id": "sample"}]},
        update_on_init=False,
    )
    data.update_force()

    with pytest.raises(KeyError):
        data.update_force()

    assert data.samples == {"sample": [{"value": 4.5}]}
    assert data.values == {"sample": 4.5}
