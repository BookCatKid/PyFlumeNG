"""Nested models retain their types when assigned or updated."""

from copy import copy

import pytest

from pyflumeng import Device, FlumeModel, UsageAlertRule
from pyflumeng.models import Location, UsageAlertSchedule, User, UserPlan, modelize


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


def test_assigning_typed_nested_models_preserves_identity_and_edits():
    location = Location({"name": "Home"})
    device = Device({"id": 1})
    device.location = location
    assert device.location is location
    location.name = "Office"
    assert device.to_dict()["location"]["name"] == "Office"

    device["location"] = location
    assert device.location is location
    assert modelize(location, Location) is location

    first = UsageAlertSchedule({"name": "Before"})
    rule = UsageAlertRule({"schedules": []})
    rule.schedules = [first, {"name": "Second"}]
    assert rule.schedules[0] is first
    assert isinstance(rule.schedules[1], UsageAlertSchedule)
    first.name = "After"
    assert rule.to_dict()["schedules"][0]["name"] == "After"


def test_nested_models_use_the_declared_resource_type():
    location = FlumeModel({"name": "Home", "custom": 42})
    device = Device({"location": location})
    assert isinstance(device.location, Location)
    assert device.location.city is None
    assert device.location.to_dict() == location.to_dict()

    schedule = UsageAlertSchedule({"schedule_id": 1})
    rule = UsageAlertRule()
    rule.update({"schedules": [schedule, FlumeModel({"schedule_id": 2})]})
    assert rule.schedules[0] is schedule
    assert isinstance(rule.schedules[1], UsageAlertSchedule)
    assert rule.schedules[1].schedule_id == 2
    assert rule.schedules[1].active is False


def test_deleting_attributes_keeps_mapping_consistent():
    device = Device({"id": 1, "location": {"name": "Home"}, "custom": 3})
    del device.location
    assert device.location is None
    assert "location" not in device
    assert len(device) == len(list(device)) == 2

    del device.custom
    assert "custom" not in device
    assert len(device) == len(list(device)) == 1
    device.clear()
    assert not device
    assert device.to_dict() == {}

    device_with_collision = Device({"id": 1, "values": [1]})
    with pytest.raises(AttributeError):
        del device_with_collision.values
    assert device_with_collision["values"] == [1]


def test_setdefault_mutates_stored_nested_values():
    rule = UsageAlertRule({"id": 5})
    rule.setdefault("shutoff_config", {})["active"] = True
    rule.setdefault("schedules", []).append(UsageAlertSchedule({"schedule_id": 42}))
    assert rule.setdefault("shutoff_config", {}) is rule.shutoff_config
    assert rule.shutoff_config.active is True
    assert rule.to_dict() == {
        "id": 5,
        "shutoff_config": {"active": True},
        "schedules": [{"schedule_id": 42}],
    }


def test_shallow_copy_tracks_fields_independently():
    rule = UsageAlertRule({"id": 5, "values": [1], "schedules": [{"schedule_id": 42}]})
    patch = copy(rule)
    assert patch.schedules is rule.schedules
    assert patch.pop("id") == 5
    patch["values"] = [2]
    patch.active = True
    assert rule.id == rule["id"] == 5
    assert rule.to_dict() == {
        "id": 5,
        "values": [1],
        "schedules": [{"schedule_id": 42}],
    }
    assert patch.to_dict() == {
        "values": [2],
        "active": True,
        "schedules": [{"schedule_id": 42}],
    }


def test_in_place_edits_to_omitted_lists_are_serialized():
    rule = UsageAlertRule({"id": 1})
    assert rule.to_dict() == {"id": 1}
    rule.schedules.append(UsageAlertSchedule({"schedule_id": 42}))
    assert rule.to_dict() == {"id": 1, "schedules": [{"schedule_id": 42}]}
    assert rule["schedules"] is rule.schedules
    assert len(rule) == len(dict(rule)) == 2
    assert not UsageAlertRule().schedules
    del rule["schedules"]
    assert rule.schedules == []
    assert rule.to_dict() == {"id": 1}


def test_empty_lists_preserve_original_presence():
    for payload in ({}, {"schedules": []}):
        rule = UsageAlertRule(payload)
        rule.schedules.append(UsageAlertSchedule({"schedule_id": 42}))
        rule.schedules.clear()
        assert rule.to_dict() == payload
