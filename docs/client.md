# FlumeClient

`FlumeClient` is the main interface for new PyFlumeNG code. Named methods cover
the documented Personal API and the endpoint families used by Flume's customer
portal. The undocumented portal endpoints may change independently of this library.

It accepts either `PersonalAuth` or `PortalAuth`. The auth object does not
select a completely different client API. Most user-scoped reads work with
either token; methods that perform known portal-only writes explicitly require
the `portal_writes` capability.

```python
import pyflumeng

auth = pyflumeng.PortalAuth(
    username="your_email",
    password="your_password",
)
client = pyflumeng.FlumeClient(auth)

devices = client.list_devices()
device_id = "sensor_device_id"
rules = client.list_usage_alert_rules(device_id)
accuracy = client.list_meter_accuracy(device_id)
```

The example uses `PortalAuth` because it gives access to both ordinary reads
and the portal surface. You could replace it with `PersonalAuth` for ordinary
reads such as `list_devices()`, `list_notifications()`, `get_current_flow()`,
and queries.

## Personal API coverage

The [official reference](https://flumetech.readme.io/reference/introduction) documents the following operations. Other methods, including active leak status, span classification and rule edits, use additional routes observed in the customer portal and Android app. Their availability depends on the account and token.

| Flume operation | SDK method |
| --- | --- |
| Password grant and access token refresh | `PersonalAuth(...)`, `refresh_token()` |
| User | `get_user()` |
| Devices | `list_devices()`, `get_device()` |
| Water data and current flow | `query()`, `get_usage_history()`, `get_current_flow()` |
| Locations | `list_locations()`, `get_location()`, `update_location()` |
| Device budgets | `list_budgets()` |
| Subscriptions | `list_subscriptions()`, `get_subscription()` |
| Notifications and usage alerts | `list_notifications()`, `list_usage_alerts()` |
| Event rules and usage alert rules | `list_event_rules()`, `list_usage_alert_rules()`, `get_usage_alert_rule()` |
| Flume support contacts | `list_contacts()` |

The [Personal API location update](https://flumetech.readme.io/reference/update-a-user-location) accepts `client.update_location(location_id, {"away_mode": True})` to enable Away Mode and `False` to disable it. Other location edits require portal authentication in this SDK.

## User-scoped reads with either token

Use `list_devices()`, `list_notifications()`, `get_leak()`, `get_current_flow()`, and `query()` regardless of authentication mode. `get_leak(device_id)` returns the device's current leak status; use `list_leaks()` to retrieve the status records as a list.

Some additional reads (spans, integration resources, and meter accuracy) are portal-only. Known portal-only writes check capabilities locally before sending requests.

### Usage history and appliance samples

`get_usage_history()` uses Flume's documented device query endpoint to return
typed time-series samples without hand-building the request payload:

```python
samples = client.get_usage_history(
    device_id,
    "2026-12-01 00:00:00",
    "2026-12-02 00:00:00",
    "MIN",
    group_multiplier=30,
    types=("ALL", "IRRIGATION"),
)

for sample in samples:
    print(sample.datetime, sample.value, sample.types)
```

`bucket` accepts `MIN`, `HR`, `DAY`, `MON`, or `YR`.
`group_multiplier` combines adjacent buckets; `sort_direction` controls
ordering. `operation` can request an aggregate such as `SUM` or `AVG`;
aggregate samples have a value but no timestamp. Date strings represent the
device's local time, without a UTC offset.

Appliance classification requires an installation supported by Flume and
typically becomes available only for completed days. When you omit `ALL` from
the appliance types, a sample may have no overall `value`. For custom device-query payloads, see [Usage queries](data.md). See also
[Flume's query guide](https://flumetech.readme.io/docs/querying-samples) and
[appliance filters](https://flumetech.readme.io/docs/querying-by-appliance).

### Android reads

These methods use routes from Flume Android 1.10.3. Use `PortalAuth` for the examples. See [leak history](leak.md#leak-history) for historical events and troubleshooting guides.

| Task | Call |
| --- | --- |
| Include device problems on each location | `list_locations(list_shared=True, status_messages=True)` |
| Read subscriptions for one location | `list_location_subscriptions(location_id)` |
| Read that location's emergency contacts | `list_location_subscriptions(location_id, emergency_contact=True)` |
| Look up installation guidance | `get_orientation_status(device_id)`, `get_compatibility_check(location_id)` |
| Identify a meter | `list_meter_brands()`, `list_meter_definitions(brand, size=None)` |
| Read the global appliance catalog | `list_all_span_types()` |
| Look up product setup links | `list_integration_products("YoLink Valve")` |
| Read account and support information | `get_location_order(location_id)`, `get_referrals()`, `list_public_urls()` |
| Check an existing location transfer | `get_data_transfer_status(location_id, job_id)` |

The compatibility flag controls whether to show the checker. Look up the meter definition for the actual compatibility result. For appliance choices available at a particular location, use `list_span_types(location_id)`.

### Android writes

These operations require `PortalAuth` and can change account or device state.

- Fetch a leak by ID before calling `submit_leak_feedback(leak, answers)`. Flume Android creates feedback when the event has no answers and edits it otherwise. Fetch the event again before another submission. `dismiss_leak_feedback(device_id)` dismisses the current prompt.
- `update_expected_usage_config(device_id, rule_id, payload)` updates a rule. The Android feedback screen sets `origin="FEEDBACK"`, `enabled=True`, `anchor_leak_id` to the event ID and `duration_backstop=24` hours. The settings screen uses `origin="SETTINGS"`.
- `authenticate_integration(product_id, code=..., state=...)` exchanges the provider callback. Pass the returned authorization and a selected device to `establish_integration()`. Keep those values private. `upload_integration_image()` accepts a base64 photo and `verify_integration()` requires the insurer ID.
- `check_meter_compatibility()` accepts a base64 image or recognized text. `upload_meter_information()` saves the meter details. `start_orientation()` explicitly requires the installation flag.
- `start_data_transfer(source_location_id, destination_location_id)` keeps the source location unless you explicitly set `delete_old_location=True`. Use the source location and returned job ID to check progress.
- `delete_all_notifications()` deletes notification history across the entire account.

### Usage spans

The portal span endpoint requires a time window, units, and a comma-separated
classification filter. `list_spans()` now builds that request explicitly
instead of accepting an undocumented bag of query parameters:

```python
spans = client.list_spans(
    device_id,
    since_datetime="2026-09-01 00:00:00",
    until_datetime="2026-09-02 00:00:00",
)

for span in spans:
    print(span.type, span.total)
    for sample in span.data:
        print(sample.datetime, sample.value)
```

The date strings use the exact `YYYY-MM-DD HH:MM:SS` format used by Flume's
current customer portal. `units` defaults to `"gallons"`. If `span_types` is
omitted, PyFlumeNG sends the portal event classification set (
`OUTDOOR`, `INDOOR`, `SHOWER`, `TOILET`, `SOFTENER`, `CLOTHES_WASHER`,
`DISH_WASHER`, `POOL`, and `REVERSE_OSMOSIS`). Pass your own sequence of strings
to filter it.

Live portal responses contained `id`, `type`, `start`, `end`, `data`,
`is_editable`, `max_flowrate`, `mode_gpm`, `origin`, `total`, `value`, and
`version`. Each `data` entry is a typed `SpanDataPoint` with `datetime` and a
numeric `value`. PersonalAuth returned 404 for this endpoint during live
validation, while PortalAuth returned the span data on a supported device.

For the portal's stacked chart, use the selected series on each bucket.
The server supplies the previous interval and its prediction flag when available.

```python
samples = client.get_dashboard_usage(
    device_id, "2026-09-01 00:00:00", "2026-09-02 00:00:00", "day"
)
for sample in samples:
    print(sample.chart_values("indoor", "outdoor", "shower"))
    if sample.previous is not None:
        print(sample.previous.chart_values("indoor", "outdoor", "shower"))
```

Use `location.dashboard_appliances` for the series available to the household.
The query includes pool and reverse osmosis readings in `sample.types`, but
the portal excludes them from its selectable series. Indoor includes every
indoor subcategory that is not separately selected.
The hour, day, week, month and year scales request comparisons of PT1H, P1D,
P1W, P1M and P1Y respectively. You can also set `previous_period` on
`get_usage_history`. The caller supplies the local start and exclusive end.

For event review, use `span.duration` and `span.chart_data` for a condensed
series. Filter location span types by `can_view` for display. Pass the selected
`SpanType` to `update_span_type` to enforce its `can_relabel` flag.

For a summary of classified events including raw IRRIGATION spans, use
`get_usage_breakdown()`. It subtracts all explicit events from the indoor
remainder regardless of which categories you display.

```python
breakdown = client.get_usage_breakdown(
    device_id,
    since_datetime="2026-09-01 00:00:00",
    until_datetime="2026-09-07 00:00:00",
)

print(breakdown.total_usage)
for category in breakdown.categories:
    print(category.display_name, category.usage, category.rounded_percentage)
```

The client queries total water use for the requested window with
`bucket="MIN"` and `operation="SUM"`. For windows longer than a day, the client groups
minutes to stay within Flume’s 1,440-point limit. It splits windows longer than 100 days into adjacent queries to keep the multiplier at or below 100. The same grouping applies
to long `scan_interval` values in `get_usage_summary()`.

In `get_usage_breakdown()`, both `OUTDOOR` and `IRRIGATION` select the combined
Outdoor category. Use `list_spans()` to request the raw classifications separately.
Indoor is the
remaining usage after subtracting all other categories from the whole-house
total. If there are no classified spans, the category list is empty.

Use `span_types` to limit the displayed categories. Percentages still use the
whole-house total, so a filtered result can add up to less than 100%. When a
filter includes Indoor, the client fetches all classifications to calculate
the residual before applying the filter.

Categories are sorted by usage descending and expose the displayed
classification key, display name, usage, exact percentage against the
whole-window query total, whole-number dashboard percentage, and contributing
span count. A derived Indoor category has `span_count == 0`. Passing
`location_id` lets PyFlumeNG use Flume's current `SpanType` display metadata;
omit it to avoid that extra request and use the built-in portal labels/readable
fallback instead.

### Budget progress

`Budget.value` is the configured target and `Budget.actual` is usage reported
for the current budget period. Convenience properties make those fields easier
to expose as dashboard entities without changing the serialized API payload:

```python
budget = client.list_budgets(device_id)[0]
print(budget.used, budget.target)
print(budget.percentage_used)
print(budget.remaining, budget.is_over_budget)
```

`used`, `remaining`, `percentage_used`, and `is_over_budget` are `None` when
Flume has not supplied an `actual` value. `percentage_used` is also `None` for
a zero/non-positive target.

Budget writes use absolute usage values in the API even though the portal form
shows percentages. `build_budget_payload()` and
`create_budget_configured()`/`update_budget_configured()` accept percentage
thresholds and convert them with the portal formula
`round(percentage * value / 100)`. `Budget.threshold_percentages` performs the
reverse conversion for display. `BudgetPeriod` contains the three portal form
types: `DAILY`, `WEEKLY`, and `MONTHLY`.

### Settings semantics

The high-level settings helpers intentionally keep the audited routes while
removing raw-payload work for common operations. Examples include
`list_emergency_contacts()` plus emergency-contact create/update/delete,
`share_location()`/`unshare_location()`, `update_span()`, typed
`get_location_profiles()`, and `list_meter_accuracy()`. Emergency contacts are
modeled as subscriptions and use the portal's email `alert_info` structure.

Audited portal-only mutation helpers enforce `portal_writes` even when using
their clean unprefixed names. This includes budget writes, subscriptions and
emergency contacts, shared access, span relabel/update, Do Not Alert and usage
rule writes, and meter-accuracy submissions. Reads remain usable with either
auth mode where the server permits them.

Configured custom usage-alert helpers also enforce the live backend's
cross-field repeat constraint: `notify_every >= 2 * duration`. Omitting
`notify_every` selects exactly `2 * duration`, while explicit smaller values are
rejected locally. The separately audited field limits remain 40.9 GPM maximum
flow and 1439 minutes maximum duration.

For writes where the portal's broader token is known to be required,
`FlumeClient` checks the auth capability before making the request. Examples
include portal usage-alert rule writes and notification edits. The documented Away Mode update is available with either authentication method. See [Authentication](auth.md) for the auth model.

The client covers users and account updates; devices, current flow and queries;
locations and profiles; notifications; usage alerts, rules and do-not-alert
schedules; leaks; budgets and subscriptions; emergency contacts and shared
access; integrations and shutoff valves; spans and classifications; feedback;
meter accuracy and support conversations; purchase options; insurers;
professional services; generated API clients; contacts; and Stripe/subscription
operations.

List methods use `list_all()` and follow pagination until all records are
returned. Use `iter_pages()` when page boundaries or response metadata matter.
Use `response()` for a typed Flume envelope, `request()` for an unwrapped future
route that does not yet have a named helper, and `raw_response()` when the
underlying `requests.Response` is required.

Every response also updates `client.rate_limit` when Flume supplies
`X-RateLimit-*` headers. Portal responses have been observed advertising a
72,000-request quota. Live reset epochs vary and are not a fixed local-midnight
boundary; see [Authentication](auth.md) for the exact observed headers and
polling implications.

Use `delete_integration(device_id, integration_id)` to unlink one integration.
Use `refresh_valve(device_id, integration_id)` to refresh and read its reported
state. An unknown state remains `None`.

For a rule assignment the portal uses
`toggle_usage_alert_schedule(device_id, rule_id, schedule_id, active)`.
It reads schedules via `list_do_not_alert_schedules(device_id)`.

The SDK also retains `update_rule_schedules`, collection-level
`delete_integration(device_id, payload=...)` and the direct
`get_do_not_alert_schedule` lookup. The current web app does not use these
three forms. Their server support is unverified.

To revoke access, pass `access.user_id` to `unshare_location`.

Configured budgets now default to a single 75% threshold. Pass
`threshold_percentages=(75, 100)` for the old thresholds.
Meter prechecks expose `can_check`. A comparison's `passed` is true for
differences up to and including ±15%. Support requests remain explicit.

To change appliance settings, use a partial location update.

```python
client.update_location(location_id, {"features": {"disaggregation": "ENABLED"}})
client.update_location(location_id, {
    "features": {"use_profile_for_disag": True},
    "profile": {"residents": 3, "shower": True},
})
```

Use `list_locations(list_shared=True, profile=True)` to read current settings
and `get_location_profiles()` for available fields. Send flat profile keys.

## Typed results

Named methods model known response fields rather than returning anonymous JSON
for every resource. For example:

```python
devices = client.list_devices()  # list[Device]
alerts = client.list_usage_alerts()  # list[UsageAlert]
rules = client.list_usage_alert_rules(device_id)  # list[UsageAlertRule]
accuracy = client.list_meter_accuracy(device_id)  # list[AccuracyResult]
```

On a live supported meter, `list_meter_accuracy()` returned a one-item list
whose object contained exactly `type`, `title`, and `description`. The model
also has optional comparison fields because related accuracy flows may return
them, but callers should not assume those fields are present on the GET.

Known fields are discoverable in an IDE and checked by static type checkers.
Models remain open to new fields added by Flume: unknown response keys remain
available and are preserved by `to_dict()`.

The [generated API reference](api-reference.md) is the canonical inventory of
public signatures and typed model fields.

## Typed portal writes

Pass a dictionary literal directly or annotate a reusable payload with its type from
`pyflumeng.types`. A variable inferred as a plain `dict` can fail static checking
because its annotation loses the individual field names and types.

```python
from pyflumeng.types import BudgetPayload

changes: BudgetPayload = {"value": 400, "thresholds": [300, 400]}
client.update_budget(device_id, budget_id, changes)
```

The payload types describe fields used by the portal and the SDK builders.
Shared create and update types allow partial edits. Use the configured methods
or payload builders for form validation. The annotations add no runtime checks.
