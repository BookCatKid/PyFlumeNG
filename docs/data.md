# Usage queries

Use `FlumeClient.get_usage_history()` to retrieve bucketed water-usage samples without constructing a query payload:

```python
from pyflumeng import FlumeClient, PersonalAuth

client = FlumeClient(
    PersonalAuth("email", "password", "client_id", "client_secret")
)

sensor_id = "sensor_device_id"
samples = client.get_usage_history(
    sensor_id,
    "2026-12-01 00:00:00",
    "2026-12-02 00:00:00",
    "HR",
    units="GALLONS",
)
for sample in samples:
    print(sample.datetime, sample.value)
```

Use the ID of a water sensor shown by `client.list_devices()`. Dates use the device's local time, formatted as `YYYY-MM-DD HH:MM:SS`. Buckets include `MIN`, `HR`, `DAY`, `MON`, and `YR`. You can also set `group_multiplier`, `operation` (such as `SUM` or `AVG`), `sort_direction`, and appliance `types`.

Flume interprets the start as inclusive and the end as exclusive. Pass `None` for `until_datetime` to use the server's current time. The [water data guide](https://flumetech.readme.io/docs/querying-samples) specifies at most one year per query and a maximum group multiplier of 100. For raw minute history, choose a grouping that returns at most 1,440 points.

The [appliance query](https://flumetech.readme.io/docs/querying-by-appliance) already includes irrigation in `OUTDOOR`. Do not add those values together. The portal breakdown helper works with separately classified spans.

## Common usage totals

Use `get_usage_summary()` for the seven common gallon totals from PyFlume's `FlumeData`, without manually calculating time windows. With the same `client` and sensor ID:

```python
summary = client.get_usage_summary(sensor_id)
print(summary.today, summary.week_to_date, summary.last_30_days)
```

`current_interval` measures gallons used in the last five complete minutes by default.
Set `scan_interval` to a positive `timedelta` in whole minutes to change that window.
Like PyFlume, the client uses hourly buckets for `last_24_hrs` and daily
buckets for `last_30_days`. Flume includes the entire first bucket, so these
totals can include usage from before the requested start time.

A field is `None` if Flume returns zero or multiple samples. The client also
returns `None` for a window whose local end time equals or precedes its start.
This can happen at midnight or when clocks go back. Multiple totals can be
`None` at once. For example, when clocks go back, both `current_interval` and
`last_60_min` can be unavailable. The client still requests all valid windows.

When you omit `device_tz`, the client looks up the timezone in the device list,
including shared sensors. For repeated polling, pass the sensor's `location.tz`
as `device_tz` to avoid an extra request each time.

## Custom queries

`query()` accepts Flume's device-query payload directly and returns typed `QueryResult` models. Query results retain all samples. When more than ten queries are supplied, the client batches them automatically. With the same `client` from above:

```python
result = client.query(
    sensor_id,
    {
        "queries": [
            {
                "request_id": "daily_total",
                "bucket": "DAY",
                "since_datetime": "2026-12-01 00:00:00",
                "until_datetime": "2026-12-02 00:00:00",
                "operation": "SUM",
                "units": "GALLONS",
            }
        ]
    },
)
print(result[0].to_dict())
```

These examples use `PersonalAuth`, but the same reads work with `PortalAuth`. Use `client.get_current_flow(device_id)` for current flow. Portal users can also retrieve classified usage with `list_spans()` and `get_usage_breakdown()`, described in the [client guide](client.md).

## Query multiple sensors

`query_many` groups requests by sensor, sends up to ten queries in each POST
and returns named series in input order. An empty series has a key with an
empty list. Missing response keys are omitted.

```python
from pyflumeng import UsageQuery

series = client.query_many({
    "home": UsageQuery(home_id, start, end, "HR", previous_period="P1D"),
    "garden": UsageQuery(garden_id, start, end, "HR", operation="SUM"),
})
```

## Export history

Use device-local times without offsets. Like the portal dialog, the client
rounds both bounds down to the output bucket and excludes the end. Hour
exports contain minutes, day exports contain hours, week and month exports
contain days, and year exports contain months. The client splits longer
ranges automatically and raises an error if a requested window is missing.

```python
from pathlib import Path

text = client.export_usage(sensor_id, "2026-01-01 00:00:00", "2026-02-01 00:00:00", "day")
Path("usage.csv").write_text(text, encoding="utf-8", newline="")
```

CSV contains datetime and the selected unit. Use `format="json"` to keep
all sample fields. Both formats are assembled in memory.
