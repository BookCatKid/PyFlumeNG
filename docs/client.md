# FlumeClient

`FlumeClient` is the synchronous API client for Flume water monitors. It
supports the documented Personal API and additional customer-portal endpoints.
Use `PersonalAuth` for the Personal API and `PortalAuth` for portal access.

```python
from pyflumeng import FlumeClient, PersonalAuth

client = FlumeClient(PersonalAuth("email", "password", "client_id", "client_secret"))
for device in client.list_devices():
    print(device.id, device.name)
```

`FlumeClient` handles authentication refresh, HTTP requests, response errors,
and pagination. It returns results directly; it does not poll, cache usage
statistics, or manage application state.

## Usage queries

`get_usage_history()` queries water usage over a caller-specified time range
and returns `list[UsageSample]`:

```python
samples = client.get_usage_history(
    "sensor_device_id",
    since_datetime="2026-12-01 00:00:00",
    until_datetime="2026-12-02 00:00:00",
    bucket="HR",
    operation="SUM",
    units="GALLONS",
)
for sample in samples:
    print(sample.datetime, sample.value)
```

The date strings are in the device's local time, without a UTC offset.
`bucket` supports `MIN`, `HR`, `DAY`, `MON`, and `YR`; use `group_multiplier`
or `types` for grouped intervals and appliance classifications.
For multiple or custom queries, call `query(device_id, payload)` with the API's
request body. The client batches queries in groups of ten.

## Portal resources

The same client offers typed resource reads for locations, notifications,
usage-alert rules, schedules, budgets, subscriptions, integrations, spans,
and diagnostics. For example:

```python
from pyflumeng import FlumeClient, PortalAuth

portal = FlumeClient(PortalAuth("email", "password"))
for rule in portal.list_usage_alert_rules("sensor_device_id"):
    print(rule.id, rule.active)

spans = portal.list_spans(
    "sensor_device_id",
    since_datetime="2026-12-01 00:00:00",
    until_datetime="2026-12-02 00:00:00",
    span_types=("OUTDOOR", "IRRIGATION"),
)
for span in spans:
    print(span.type, span.total)
```

`list_spans()` requires an explicit classification filter, rather than
selecting the web portal's dashboard categories on behalf of the caller.
Known portal-only mutations, such as updating rules, schedules, shared
access, and budgets, require `PortalAuth`.

Use the endpoint methods with the actual JSON payloads accepted by Flume:

```python
portal.update_usage_alert_rule(
    "sensor_device_id", "rule_id", {"active": False}
)
portal.update_subscription("subscription_id", {"notification_types": 111})
portal.update_span("sensor_device_id", "span_id", {"type": "IRRIGATION"})
```

The SDK preserves unknown fields in its typed models and their `to_dict()`
representations. It does not calculate dashboard totals or construct portal
form submissions; applications control those decisions.

## Lower-level operations

`list_all()` follows pagination and returns resource models. Use `iter_pages()`
for individual pages, `response()` for a typed response envelope, `request()`
for arbitrary API routes, and `raw_response()` to obtain a `requests.Response`.

The client tracks the latest server-advertised quota in `client.rate_limit`.
Flume's customer-portal endpoints are undocumented and may change independently
of this SDK. See the [API reference](api-reference.md) for all resource methods.
