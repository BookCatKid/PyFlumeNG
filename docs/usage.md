# Usage alerts and rules

Both authentication modes can read usage alerts and rules. The example uses `PortalAuth` because creating, modifying, and deleting rules requires the portal token:

```python
from pyflumeng import FlumeClient, PortalAuth

client = FlumeClient(PortalAuth("email", "password"))
device_id = "device_id"

alerts = client.list_usage_alerts()
for rule in client.list_usage_alert_rules(device_id):
    print(rule.id, rule.name, rule.active)
```

## Writing rules

Create a custom rule with validated arguments rather than hand-building its JSON payload:

```python
client.create_usage_alert_rule_configured(
    device_id,
    name="Continuous flow",
    flow_rate=2.0,
    duration=30,
)
```

To disable an existing rule, call `client.set_usage_alert_rule_active(device_id, "rule_id", False)`. Known portal-only writes raise `FlumeCapabilityError` when attempted with `PersonalAuth`.

## Schedules and related portal operations

`FlumeClient` exposes the broader portal surface: event rules, usage-alert rule
CRUD, do-not-alert schedules, rule/schedule association, and shutoff
configuration. `UsageAlertRule.schedules` is modeled as
`list[UsageAlertSchedule]` and serializes back through `to_dict()`. The nested
schedule association returned on a rule is a compact object with
`schedule_id`, `active`, `name`, and `description`; it is different from the
full `DoNotAlertSchedule` resource returned by the do-not-alert schedule
endpoint.

List schedules and inspect their settings with the same client:

```python
for schedule in client.list_do_not_alert_schedules(device_id):
    print(schedule.id, schedule.name)
```

Use `create_do_not_alert_schedule()`, `update_do_not_alert_schedule()`, and `delete_do_not_alert_schedule()` to manage them. These writes also require `PortalAuth`.

## Structured alert history

`client.list_usage_alerts()` is the typed form of
`GET /users/{user_id}/usage-alerts`. Filter by `device_id` or use `flume_leak=True` for Smart Leak alerts. The [usage alert endpoint](https://flumetech.readme.io/reference/fetch-user-usage-alerts) has no documented `read` filter. Each `UsageAlert` includes a nested
`UsageAlertQuery` with the stored request ID, bucket, local since/until strings,
and timezone, plus a `duration_minutes` convenience property when the timestamps
are parseable.

## Validated rule payloads

For custom rules, `build_usage_alert_rule_payload()` and the configured
create/update helpers enforce the current portal form: a 1–32 character name,
flow rate from 0 through 40.9 gallons/minute, duration from 5 through 1439
minutes, and repeat notification interval no greater than 20100 minutes. Live
API validation adds one rule the portal form itself does not make obvious:
`notify_every` must be at least **twice the rule duration**. For example,
`duration=60` accepts `notify_every=120` but rejects `119`; the maximum tested
duration `1439` accepts `2878` but rejects `2877`. Violating this live backend
constraint produces HTTP 400 / API code 94 rather than a useful field-level
validation message.

If `notify_every` is omitted for a custom rule, PyFlumeNG now chooses the safe
minimum automatically: `2 * duration`. Passing an explicit smaller value raises
`ValueError` before any request is sent. This avoids the previous default of
zero, which the backend rejects for ordinary custom-rule creation.

The built-in Smart Leak rule is deliberately different. The portal does not
send `name`, `flow_rate`, or `shutoff_config` when editing an
`advanced_low_flow` rule. Use `build_smart_leak_rule_payload()` or
`update_smart_leak_rule_configured()` to avoid sending those fields.

For Do Not Alert schedules,
`build_do_not_alert_schedule_payload()`/the configured CRUD helpers accept
weekdays `SU` through `SA`, normalize times to `HH:mm:ss`, require at least four
minutes between start and end, and constrain weekly interval to 1–10. Empty
`span_types` is omitted exactly like the portal form.

See the [API reference](api-reference.md) for every method and return type.
