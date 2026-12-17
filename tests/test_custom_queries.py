"""Flume device queries retain their results and error contracts."""

from copy import deepcopy

import pytest

from pyflumeng import FlumeClient, PersonalAuth, PortalAuth
from pyflumeng.constants import API_BASE_URL, PORTAL_API_URL
from pyflumeng.errors import FlumeHTTPError, FlumeRateLimitError, FlumeResponseError

from .constants import CONST_FLUME_TOKEN


@pytest.mark.parametrize("portal", [False, True])
def test_custom_queries_are_batched_without_losing_results(requests_mock, portal):
    auth = (
        PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
        if portal
        else PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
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
    results = FlumeClient(auth).query("meter", payload)

    assert [len(queries) for queries in calls] == [10, 1]
    assert len(results) == 1
    assert results[0].to_dict() == {
        f"sample_{i}": [{"value": float(i)}] for i in range(11)
    }
    assert payload == original


@pytest.mark.parametrize("portal", [False, True])
def test_batched_queries_preserve_underscore_request_ids(requests_mock, portal):
    auth = (
        PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
        if portal
        else PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    )
    base_url = PORTAL_API_URL if portal else API_BASE_URL
    url = f"{base_url}/users/{auth.user_id}/devices/meter/query"

    def respond(request, context):
        return {
            "data": [
                {
                    query["request_id"]: [{"value": 1}]
                    for query in request.json()["queries"]
                }
            ]
        }

    requests_mock.post(url, json=respond)
    query_ids = ["_special"] + [f"sample_{index}" for index in range(10)]
    result = FlumeClient(auth).query(
        "meter", {"queries": [{"request_id": key} for key in query_ids]}
    )

    assert requests_mock.call_count == 2
    assert result[0].to_dict() == {key: [{"value": 1}] for key in query_ids}
    assert result[0]["_special"] == [{"value": 1}]


def test_query_preserves_multiple_samples(requests_mock):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/{auth.user_id}/devices/meter/query"
    samples = [
        {"datetime": "2026-12-01 00:00:00", "value": 1.5},
        {"datetime": "2026-12-01 00:01:00", "value": 2.0},
    ]
    requests_mock.post(
        url,
        json={"data": [{"series": samples, "empty": [], "single": [{"value": 5.0}]}]},
    )
    result = FlumeClient(auth).query("meter", {"queries": [{"request_id": "series"}]})
    assert result[0].to_dict() == {
        "series": samples,
        "empty": [],
        "single": [{"value": 5.0}],
    }


@pytest.mark.parametrize("status", [400, 429])
def test_query_http_errors(requests_mock, status):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/{auth.user_id}/devices/meter/query"
    requests_mock.post(url, status_code=status, json={"success": False})
    with pytest.raises(FlumeHTTPError) as raised:
        FlumeClient(auth).query("meter", {"queries": []})
    assert isinstance(raised.value, FlumeResponseError)
    assert raised.value.status_code == status
    assert isinstance(raised.value, FlumeRateLimitError) is (status == 429)


def test_query_rejects_unsuccessful_envelope(requests_mock):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/{auth.user_id}/devices/meter/query"
    requests_mock.post(url, json={"success": False, "message": "Query rejected"})
    with pytest.raises(FlumeHTTPError, match="unsuccessful") as raised:
        FlumeClient(auth).query("meter", {"queries": []})
    assert raised.value.envelope["message"] == "Query rejected"


def test_query_rate_limit_retry_metadata(requests_mock):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/{auth.user_id}/devices/meter/query"
    requests_mock.post(
        url, status_code=429, headers={"Retry-After": "24"}, json={"success": False}
    )
    with pytest.raises(FlumeRateLimitError) as raised:
        FlumeClient(auth).query("meter", {"queries": []})
    assert raised.value.retry_after == "24"


def test_query_malformed_responses(requests_mock):
    auth = PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    url = f"{API_BASE_URL}/users/{auth.user_id}/devices/meter/query"
    requests_mock.post(url, [{"text": "not-json"}, {"json": []}])
    client = FlumeClient(auth)
    for _ in range(2):
        with pytest.raises(FlumeResponseError):
            client.query("meter", {"queries": []})
