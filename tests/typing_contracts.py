"""Static assertions for callers of the installed, typed API."""

from collections.abc import Iterator
from io import BytesIO
from typing import assert_type

from pyflumeng import (
    BudgetPeriod,
    CreatedResource,
    DataTransferStatus,
    Device,
    DeviceProblem,
    FlumeClient,
    FlumeModel,
    FlumeResponse,
    Integration,
    IntegrationAuthorization,
    IntegrationInfo,
    Leak,
    LeakCategory,
    LeakEvent,
    LeakFinder,
    LeakQuery,
    MeterDefinition,
    MeterInfo,
    OrientationStatus,
    Subscription,
    SubscriptionAlertInfo,
    UsageAlert,
    UsageAlertQuery,
    UsageQuery,
    UsageSample,
    build_budget_payload,
    build_do_not_alert_schedule_payload,
    build_emergency_contact_payload,
    build_usage_alert_rule_payload,
)
from pyflumeng.types import (
    BudgetPayload,
    DoNotAlertSchedulePayload,
    JSONDict,
    JSONValue,
    ResourceId,
    SubscriptionPayload,
    UsageAlertRulePayload,
)


def check_client(client: FlumeClient) -> None:
    window = UsageQuery("d", "start", "end", "HR", previous_period="P1D")
    assert_type(client.query_many({"home": window}), dict[str, list[UsageSample]])
    assert_type(client.export_usage("d", "start", "end", "day"), str)
    assert_type(
        client.get_dashboard_usage("d", "start", "end", "day")[0].previous,
        UsageSample | None,
    )
    assert_type(client.get_active_leak("d"), Leak | None)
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
    assert_type(client.get_latest_leak("d"), Leak | None)
    history = client.list_leak_history("d", active=False, type="LEAK")
    assert_type(history, list[Leak])
    assert_type(history[0].whole_query, LeakQuery | None)
    assert_type(history[0].leak_events, list[LeakEvent])
    assert_type(client.get_leak_finder(1), LeakFinder | None)
    assert_type(client.list_leak_categories(1), list[LeakCategory])
    assert_type(
        client.list_location_subscriptions(1, emergency_contact=True),
        list[Subscription],
    )
    assert_type(
        client.list_locations(status_messages=True)[0].status_messages,
        list[DeviceProblem],
    )
    assert_type(client.list_meter_brands(), list[str])
    assert_type(client.list_meter_definitions("brand", "size"), list[MeterDefinition])
    assert_type(client.get_orientation_status("d"), OrientationStatus | None)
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


def check_portal_writes(client: FlumeClient) -> None:
    budget = build_budget_payload("Garden", BudgetPeriod.MONTHLY, 500)
    assert_type(budget, BudgetPayload)
    client.create_budget("meter", budget)
    client.update_budget("meter", 1, {"value": 400})

    rule = build_usage_alert_rule_payload("Leak", 1.5, 15)
    assert_type(rule, UsageAlertRulePayload)
    client.create_usage_alert_rule("meter", rule)
    client.update_usage_alert_rule("meter", 1, {"shutoff_config": {"active": True}})

    schedule = build_do_not_alert_schedule_payload("Garden", "07:00", "08:00", ["MO"])
    assert_type(schedule, DoNotAlertSchedulePayload)
    client.create_do_not_alert_schedule("meter", schedule)

    contact = build_emergency_contact_payload("Ada", "ada@example.com")
    assert_type(contact, SubscriptionPayload)
    client.create_location_subscription(1, contact)
    client.update_location(1, {"away_mode": True})


def check_android_writes(client: FlumeClient, leak: Leak) -> None:
    assert_type(
        client.submit_leak_feedback(
            leak, {"classification": "LEAK", "is_damaging": "NO"}
        ),
        CreatedResource | None,
    )
    client.submit_leak_feedback(
        leak, {"classification": "NOT_LEAK", "is_helpful": False}
    )
    client.submit_leak_feedback(
        leak, {"classification": "UNINTENTIONAL", "discovery_time": "ONE_DAY"}
    )
    client.update_expected_usage_config(
        "d",
        1,
        {
            "enabled": True,
            "origin": "FEEDBACK",
            "duration_backstop": 24,
            "anchor_leak_id": 2,
        },
    )
    assert_type(client.start_data_transfer(1, 2), DataTransferStatus | None)
    assert_type(client.check_meter_compatibility({"text": ["brand"]}), MeterInfo | None)
    auth = client.authenticate_integration(1, code="code", state="state")
    assert_type(auth, IntegrationAuthorization | None)
    if auth and auth.auth and auth.devices:
        assert_type(
            client.establish_integration("d", 1, auth.auth, auth.devices[0]),
            CreatedResource | None,
        )
