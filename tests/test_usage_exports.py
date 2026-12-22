"""Named query batches and the portal export dialog."""

import csv
import json

import pytest

from pyflumeng import FlumeClient, PortalAuth, UsageQuery
from pyflumeng.constants import PORTAL_API_URL
from pyflumeng.errors import FlumeResponseError

from .constants import CONST_FLUME_TOKEN

ROOT = f"{PORTAL_API_URL}/users/user_id/devices"


@pytest.fixture
def client():
    return FlumeClient(PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN))


def test_query_many_correlates_by_device_and_name(client, requests_mock):
    def reply(request, context):
        return {
            "data": [
                {
                    q["request_id"]: {"value": int(q["request_id"])}
                    for q in reversed(request.json()["queries"])
                }
            ]
        }

    for meter in ("one", "two"):
        requests_mock.post(f"{ROOT}/{meter}/query", json=reply)
    batch = {
        str(i): UsageQuery(
            "two" if i == 3 else "one",
            "2026-12-01 00:00:00",
            None,
            "HR",
            operation="SUM",
        )
        for i in range(12)
    }
    result = client.query_many(batch)
    assert list(result) == list(batch)
    assert [values[0].value for values in result.values()] == list(range(12))
    assert [
        (r.path.split("/")[-2], len(r.json()["queries"]))
        for r in requests_mock.request_history
    ] == [("one", 10), ("one", 1), ("two", 1)]
    assert client.query_many({}) == {}


@pytest.mark.parametrize(
    "scale,until,split",
    [
        ("hour", "2026-01-01 09:56:00", "2026-01-01 04:58:00"),
        ("day", "2026-01-14 00:00:00", "2026-01-13 10:00:00"),
        ("week", "2026-05-01 00:00:00", "2026-04-09 00:00:00"),
        ("month", "2026-05-01 00:00:00", "2026-04-09 00:00:00"),
        ("year", "2028-01-01 00:00:00", "2027-11-01 00:00:00"),
    ],
)
def test_export_adjacent_windows(client, requests_mock, scale, until, split):
    start = "2026-01-01 00:00:00"

    def reply(request, context):
        windows = request.json()["queries"]
        assert [(q["since_datetime"], q["until_datetime"]) for q in windows] == [
            (start, split),
            (split, until),
        ]
        return {
            "data": [
                {
                    q["request_id"]: [
                        {
                            "datetime": q["since_datetime"],
                            "value": 0,
                            "predicted": False,
                        }
                    ]
                    for q in reversed(windows)
                }
            ]
        }

    requests_mock.post(ROOT + "/one/query", json=reply)
    data = client.export_usage("one", start, until, scale, units="CUBIC_FEET")
    assert list(csv.reader(data.splitlines())) == [
        ["datetime", "cubic feet"],
        [start, "0"],
        [split, "0"],
    ]
    data = client.export_usage("one", start, until, scale, format="json")
    assert json.loads(data) == [
        {"datetime": stamp, "value": 0, "predicted": False} for stamp in (start, split)
    ]


def test_missing_window_is_not_an_empty_window(client, requests_mock):
    requests_mock.post(ROOT + "/one/query", json={"data": [{"export_0": []}]})
    start = "2026-01-01 00:00:00"
    assert (
        client.export_usage("one", start, "2026-01-01 04:58:00", "hour", format="json")
        == "[]"
    )
    with pytest.raises(FlumeResponseError, match="missing"):
        client.export_usage("one", start, "2026-01-01 04:59:00", "hour")
    with pytest.raises(ValueError):
        client.export_usage("one", start, start, "hour")
    with pytest.raises(ValueError):
        client.export_usage("one", start, "2030-01-01 00:00:00", "hour")
    assert requests_mock.call_count == 2
