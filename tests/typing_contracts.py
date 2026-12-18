"""Static assertions for callers of the installed, typed API."""

from collections.abc import Iterator
from io import BytesIO
from typing import assert_type

from pyflumeng import (
    Device,
    FlumeClient,
    FlumeModel,
    FlumeResponse,
    Integration,
    IntegrationInfo,
    Leak,
    Subscription,
    SubscriptionAlertInfo,
    UsageAlert,
    UsageAlertQuery,
)
from pyflumeng.types import JSONDict, JSONValue, ResourceId


def check_client(client: FlumeClient) -> None:
    path = "/devices"
    assert_type(client.list_devices(location=True, type=2), list[Device])
    assert_type(client.get_device("meter", location=True), Device | None)
    assert_type(
        client.list_usage_alerts(flume_leak=True, sort_direction="DESC"),
        list[UsageAlert],
    )
    assert_type(
        client.list_subscriptions(notification_types=5, device_type=2),
        list[Subscription],
    )
    assert_type(
        client.list_integrations("meter", type="SHUTOFF_VALVE"), list[Integration]
    )
    assert_type(client.list_leaks("meter", read=False), list[Leak])
    valve = client.list_shutoff_integrations("meter")[0]
    assert_type(valve.info, IntegrationInfo | None)
    if valve.info is not None:
        assert_type(valve.info.state, str | None)
    client.get_usage_history(
        "meter",
        "start",
        None,
        "min",
        operation="AVG",
        units="liters",
        sort_direction="desc",
    )
    api_client = client.list_clients(limit=1)[0]
    assert_type(api_client.name, str | None)
    assert_type(api_client.secret, str | None)
    assert_type(client.list_all(path), list[FlumeModel])
    assert_type(client.list_all(path, model=Device), list[Device])
    assert_type(client.iter_pages(path, model=Device), Iterator[FlumeResponse[Device]])
    page = next(client.iter_pages(path, {"limit": 10}, Device))
    assert_type(page.data, Device | list[Device] | None)
    assert_type(page.status_code, int | None)
    assert_type(client.data_one("GET", path, Device), Device | None)
    assert_type(client.data("GET", path, Device), Device | list[Device] | None)
    assert_type(client.data("GET", path), JSONValue)
    assert_type(client.response("GET", path), FlumeResponse[JSONValue])
    assert_type(client.request("POST", path, files={"file": BytesIO()}), JSONDict)
    assert_type(client.list_notifications(read=None)[0].read, bool)


def check_models(subscription: Subscription, query: UsageAlertQuery) -> None:
    assert_type(subscription.alert_info, SubscriptionAlertInfo | str | None)
    assert_type(query.device_id, list[ResourceId])
