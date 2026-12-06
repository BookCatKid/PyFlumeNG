# Usage alerts and rules

Use `list_usage_alerts()` for triggered alerts and `list_usage_alert_rules()`
for rules configured on a device. Reads work with either authentication mode;
rule mutations require `PortalAuth`.

```python
from pyflumeng import FlumeClient, PortalAuth

client = FlumeClient(PortalAuth("email", "password"))
device_id = "sensor_device_id"
for rule in client.list_usage_alert_rules(device_id):
    print(rule.id, rule.name, rule.active)
```

## Rule operations

Create, update, or delete rules by passing the API payload explicitly:

```python
client.create_usage_alert_rule(device_id, {
    "name": "Continuous flow",
    "flow_rate": 2.0,
    "duration": 30,
    "notify_every": 60,
    "active": True,
    "advanced_low_flow": False,
})
client.update_usage_alert_rule(device_id, "rule_id", {"active": False})
client.delete_usage_alert_rule(device_id, "rule_id")
```

The Portal API requires `notify_every` to be at least twice `duration` for
custom rules, with both values expressed in minutes. The built-in Smart Leak
rule uses a different payload: its edits omit `name`, `flow_rate`, and
`shutoff_config`. Flume validates the payload server-side.

## Schedules and related endpoints

`list_do_not_alert_schedules()`, `get_do_not_alert_schedule()`,
`create_do_not_alert_schedule()`, `update_do_not_alert_schedule()`, and
`delete_do_not_alert_schedule()` operate on schedule resources.

`update_rule_schedules()` updates a rule's schedule associations. For an
individual associated schedule, `update_rule_schedule()` sends a PATCH to the
corresponding resource:

```python
client.update_rule_schedule(
    device_id, "rule_id", "schedule_id", {"active": False}
)
```

`UsageAlertRule.schedules` contains typed schedule associations. The full
`DoNotAlertSchedule` resource has its own fields and recurrence rule.

For arbitrary query windows, use `client.get_usage_history()` or
`client.query()` as documented in [Usage queries](data.md).
