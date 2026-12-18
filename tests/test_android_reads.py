"""Read contracts from Flume Android 1.10.3."""

import pytest

from pyflumeng import FlumeClient, FlumeResponseError, PortalAuth, UsageAlertRule
from pyflumeng.constants import PORTAL_API_URL

from .constants import CONST_FLUME_TOKEN

USER = f"{PORTAL_API_URL}/users/user_id"
DEVICE = f"{USER}/devices/d"
LOCATION = f"{USER}/locations/7"


@pytest.fixture
def client():
    return FlumeClient(PortalAuth("user", "password", flume_token=CONST_FLUME_TOKEN))


def test_history_and_dashboard_use_distinct_sort_orders(client, requests_mock):
    url = f"{DEVICE}/leaks"
    requests_mock.get(
        url
        + "?sort_field=start_datetime&sort_direction=DESC&active=false&type=TOILET&limit=1&offset=0",
        json={
            "data": [
                {
                    "id": 3,
                    "feedback": {"classification": "LEAK"},
                    "leak_events": [{"gpm": "0.5"}],
                }
            ],
            "pagination": {"next": url + "?offset=1"},
        },
    )
    requests_mock.get(
        url + "?offset=1&active=false&type=TOILET", json={"data": [{"id": 1}]}
    )
    requests_mock.get(
        url + "?limit=1&sort_field=id&sort_direction=DESC",
        json={"data": [{"id": 4}], "pagination": {"next": url + "?offset=2"}},
        complete_qs=True,
    )
    history = client.list_leak_history("d", type="TOILET", active=False, limit=1)
    assert [leak.id for leak in history] == [3, 1]
    assert history[0].feedback.classification == "LEAK"
    assert history[0].leak_events[0].gpm == "0.5"
    assert client.get_latest_leak("d").id == 4


def test_choose_chart_window(client, requests_mock):
    window = {
        "bucket": "MIN",
        "since_datetime": "2026-12-01 00:00:00",
        "until_datetime": "2026-12-01 02:00:00",
    }
    requests_mock.get(
        f"{DEVICE}/leaks/3",
        json={
            "data": [
                {
                    "device_id": "d",
                    "whole_query": window,
                    "recent_usage_query": dict(
                        window, since_datetime="2026-12-01 01:00:00", group_multiplier=5
                    ),
                }
            ]
        },
    )
    requests_mock.post(
        f"{DEVICE}/query", json={"data": [{"usage_history": [{"value": 3.5}]}]}
    )
    leak = client.get_leak("d", 3)
    assert client.get_leak_usage(leak)[0].value == 3.5
    assert requests_mock.last_request.json()["queries"][0]["group_multiplier"] == 5
    client.get_leak_usage(leak, whole=True)
    query = requests_mock.last_request.json()["queries"][0]
    assert query["since_datetime"] == window["since_datetime"]
    assert query["group_multiplier"] == 1


def test_leak_finder_preserves_categories_when_count_is_zero(client, requests_mock):
    category = {"leak_category": "TOILET", "guide_url": None}
    url = f"{LOCATION}/leak-finder"
    requests_mock.get(
        url,
        json={
            "data": [
                {
                    "general_categories": {"indoor": [category]},
                    "precheck_categories": [category],
                }
            ]
        },
    )
    requests_mock.get(url + "?as_list=true", json={"data": [category], "count": 0})
    finder = client.get_leak_finder(7)
    assert finder.general_categories.indoor[0].leak_category == "TOILET"
    assert finder.precheck_categories[0].guide_url is None
    assert client.list_leak_categories(7)[0].to_dict() == category


def test_location_status_and_contacts(client, requests_mock):
    requests_mock.get(
        USER + "/locations?status_messages=true",
        json={"data": [{"status_messages": [{"problem": "SENSOR_MOVED"}]}]},
    )
    assert (
        client.list_locations(status_messages=True)[0].status_messages[0].problem
        == "SENSOR_MOVED"
    )
    for emergency in (True, False):
        requests_mock.get(
            f"{LOCATION}/subscriptions?emergency_contact={str(emergency).lower()}",
            json={"data": [{"emergency_contact": emergency}]},
        )
        assert (
            client.list_location_subscriptions(7, emergency_contact=emergency)[
                0
            ].emergency_contact
            is emergency
        )
    rule = UsageAlertRule(expected_usage_config={"enabled": True, "anchor_gpm": 0.5})
    assert rule.expected_usage_config.anchor_gpm == 0.5


def test_meter_setup(client, requests_mock):
    requests_mock.get(PORTAL_API_URL + "/meter-brands", json={"data": ["Example"]})
    assert client.list_meter_brands() == ["Example"]
    requests_mock.get(
        PORTAL_API_URL + "/meter-definitions?brand=Example&check_no_size=true",
        json={"data": [{"model": "A"}]},
    )
    assert client.list_meter_definitions("Example")[0].model == "A"
    assert "size" not in requests_mock.last_request.qs
    client.list_meter_definitions("Example", "1")
    assert requests_mock.last_request.qs["size"] == ["1"]
    requests_mock.get(DEVICE + "/orient", json={"data": [{"oriented": "UNKNOWN"}]})
    assert client.get_orientation_status("d").oriented == "UNKNOWN"
    requests_mock.get(
        LOCATION + "/check-compatibility",
        json={"data": [{"check_compatibility": True}]},
    )
    assert client.get_compatibility_check(7).check_compatibility
    requests_mock.get(PORTAL_API_URL + "/meter-brands", json={"data": [None]})
    with pytest.raises(FlumeResponseError):
        client.list_meter_brands()


def test_catalogs(client, requests_mock):
    requests_mock.get(PORTAL_API_URL + "/span-types", json={"data": [{"value": 42}]})
    assert client.list_all_span_types()[0].value == 42
    requests_mock.get(PORTAL_API_URL + "/urls", json={"data": [{"name": "Help"}]})
    assert client.list_public_urls()[0].name == "Help"
    requests_mock.get(
        PORTAL_API_URL + "/integration-products?name=YoLink+Valve",
        json={"data": [{"id": 1}]},
    )
    assert client.list_integration_products("YoLink Valve")[0].id == 1


def test_account_reads(client, requests_mock):
    requests_mock.get(
        USER + "/referrals", json={"data": [{"monthly_referral_count": 3}]}
    )
    assert client.get_referrals().monthly_referral_count == 3
    requests_mock.get(LOCATION + "/order", json={"data": [{"order_found": False}]})
    assert client.get_location_order(7).order_found is False
    requests_mock.get(
        LOCATION + "/data-transfer/abc",
        json={"data": [{"id": "abc", "time_remaining": 4.5}]},
    )
    assert client.get_data_transfer_status(7, "abc").time_remaining == 4.5
