"""Nested models retain their types when assigned or updated."""

from pyflumeng import Device, UsageAlertRule
from pyflumeng.models import Location, UsageAlertSchedule, User, UserPlan


def test_nested_model_stays_typed_after_assignment_and_update():
    user = User({"id": 1, "plan": {"id": 2}})
    assert isinstance(user.plan, UserPlan)

    user.plan = {"id": 3, "unknown_field": "retained"}
    assert isinstance(user.plan, UserPlan)
    assert user.plan.id == 3

    user.update({"plan": {"id": 4}})
    assert isinstance(user.plan, UserPlan)
    assert user.to_dict()["plan"] == {"id": 4}

    user.plan = None
    assert user.to_dict()["plan"] is None


def test_nested_list_and_item_assignment():
    rule = UsageAlertRule({"schedules": [{"schedule_id": 1}]})
    assert isinstance(rule.schedules[0], UsageAlertSchedule)

    rule.update({"schedules": [{"schedule_id": 2}]})
    assert isinstance(rule.schedules[0], UsageAlertSchedule)
    assert rule.schedules[0].schedule_id == 2
    assert rule.to_dict()["schedules"] == [{"schedule_id": 2}]

    device = Device({"id": 1})
    device["location"] = {"name": "Home"}
    assert isinstance(device.location, Location)
    assert device.to_dict()["location"] == {"name": "Home"}


def test_unknown_field_named_nested_does_not_shadow_class_registry():
    user = User({"nested": "future API field", "plan": {"id": 2}})
    assert isinstance(user.plan, UserPlan)
    assert user.to_dict()["nested"] == "future API field"

    user.update({"plan": {"id": 3}})
    assert isinstance(user.plan, UserPlan)


def test_writable_properties_update_their_underlying_fields():
    rule = UsageAlertRule({"duration": 30, "notify_every": 60})

    rule.duration_hour_min = {"hour": 2, "min": 5}
    rule.notify_every_day_hour = {"day": 1, "hour": 2}

    assert rule.duration == 125
    assert rule.notify_every == 1560
    assert rule.duration_hour_min == {"hour": 2, "min": 5}
    assert rule.notify_every_day_hour == {"day": 1, "hour": 2}
    assert rule.to_dict() == {"duration": 125, "notify_every": 1560}


def test_writable_property_names_from_api_remain_mapping_fields():
    payload = {
        "duration": 30,
        "notify_every": 60,
        "duration_hour_min": {"hour": 4, "min": 1},
        "notify_every_day_hour": {"day": 2, "hour": 3},
    }
    rule = UsageAlertRule(payload)

    assert rule.duration == 30
    assert rule.notify_every == 60
    assert rule.duration_hour_min == {"hour": 0, "min": 30}
    assert rule["duration_hour_min"] == {"hour": 4, "min": 1}
    assert rule.to_dict() == payload

    rule["duration_hour_min"] = {"hour": 3, "min": 15}
    rule.update({"notify_every_day_hour": {"day": 1, "hour": 4}})
    assert rule.duration == 30
    assert rule.notify_every == 60
    assert rule["duration_hour_min"] == {"hour": 3, "min": 15}
    assert rule["notify_every_day_hour"] == {"day": 1, "hour": 4}
    assert dict(rule) == rule.to_dict()

    del rule["duration_hour_min"]
    assert rule.duration_hour_min == {"hour": 0, "min": 30}
    assert "duration_hour_min" not in rule
