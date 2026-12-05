"""Legacy usage queries honor their units and make requests without artificial delays."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from requests import Session

from pyflumeng import FlumeData, PersonalAuth, PortalAuth
from pyflumeng.constants import API_BASE_URL, PORTAL_API_URL

from .constants import CONST_FLUME_TOKEN


def test_default_query_units_are_configurable():
    payload = FlumeData.generate_api_query_payload(
        timedelta(minutes=5), "UTC", units="cubic_meters"
    )
    assert len(payload["queries"]) == 7
    assert {query["units"] for query in payload["queries"]} == {"CUBIC_METERS"}

    default = FlumeData.generate_api_query_payload(timedelta(minutes=5), "UTC")
    assert {query["units"] for query in default["queries"]} == {"GALLONS"}


@pytest.mark.parametrize("portal", [False, True])
def test_legacy_update_does_not_delay_requests(requests_mock, portal):
    auth = (
        PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN)
        if portal
        else PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN)
    )
    base = PORTAL_API_URL if portal else API_BASE_URL
    url = f"{base}/users/{auth.user_id}/devices/meter/query"
    expected_ids = [
        query["request_id"]
        for query in FlumeData.generate_api_query_payload(timedelta(minutes=1), "UTC")[
            "queries"
        ]
    ]
    requests_mock.post(
        url,
        json={"data": [{key: [{"value": 1.5}] for key in expected_ids}]},
    )
    data = FlumeData(
        auth,
        "meter",
        "UTC",
        lookback=timedelta(minutes=1),
        http_session=Session(),
        units="liters",
    )

    with patch("time.sleep", side_effect=AssertionError("Unexpected polling delay")):
        for _ in range(3):
            data.update()
        data.update()

    assert requests_mock.call_count == 4
    assert data.values == {key: 1.5 for key in expected_ids}
    assert all(
        {query["units"] for query in request.json()["queries"]} == {"LITERS"}
        for request in requests_mock.request_history
    )


@pytest.mark.parametrize("unit", ["gallonss", "yards", ""])
def test_invalid_default_units_rejected_locally(unit):
    with pytest.raises(ValueError, match="Unsupported Flume unit"):
        FlumeData.generate_api_query_payload(timedelta(minutes=1), "UTC", units=unit)

    with pytest.raises(ValueError, match="Unsupported Flume unit"):
        FlumeData(
            PersonalAuth("user", "password", "id", "secret", CONST_FLUME_TOKEN),
            "meter",
            "UTC",
            units=unit,
        )
