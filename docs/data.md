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

## Common usage totals

Use `get_usage_summary()` for the seven common gallon totals from PyFlume's `FlumeData`, without manually calculating time windows. With the same `client` and sensor ID:

```python
summary = client.get_usage_summary(sensor_id)
print(summary.today, summary.week_to_date, summary.last_30_days)
```

`scan_interval=timedelta(minutes=5)` is the default lookback for `current_interval`, which is a volume in gallons, not a flow rate. Pass a different `timedelta` to change that window. The other six totals use their respective device-local time windows. Results are a typed `UsageSummary`, with `None` for any window without exactly one summary sample. When `device_tz` is omitted, the client finds the timezone from the sensor's
location in an additional device-list request. Pass `device_tz` to make each
fresh summary a single API query.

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
