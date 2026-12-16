# Migrating from PyFlume

This guide compares upstream PyFlume 0.8.7 with PyFlumeNG. PyFlumeNG replaces the separate resource helpers with `FlumeClient`. Install `PyFlumeNG` (Python 3.11+) and import from `pyflumeng` instead of `pyflume`.

## Replacing the old helpers

| PyFlume | PyFlumeNG |
| --- | --- |
| `FlumeAuth(...)` | `PersonalAuth(...)` |
| `FlumeDeviceList(auth).device_list` | `client.list_devices()` |
| `FlumeLeakList(auth, device_id).leak_alert_list` | `client.list_leaks(device_id)` |
| `FlumeNotificationList(auth).notification_list` | `client.list_notifications()` |
| `FlumeUsageAlertList(auth).usage_alert_list` | `client.list_usage_alerts()` |
| `FlumeData(...).values` and `.update()` | `client.get_usage_summary(device_id, device_tz=...)`; see below |

For example, replace:

```python
from pyflume import FlumeAuth, FlumeLeakList

auth = FlumeAuth("email", "password", "client_id", "client_secret")
leaks = FlumeLeakList(auth, device_id).leak_alert_list
```

with:

```python
from pyflumeng import FlumeClient, PersonalAuth

auth = PersonalAuth("email", "password", "client_id", "client_secret")
client = FlumeClient(auth)
leaks = client.list_leaks(device_id)
```

The old helper classes fetched their initial results during construction. The new `list_*()` methods fetch results when called and follow pagination automatically; there are no separate `get_next_*()` calls. Results are typed models rather than plain dictionaries. Access fields as attributes (such as `leak.active`) or mapping keys (such as `leak["active"]`), and use `to_dict()` when plain JSON-serializable data is needed.

If you supplied a custom session or timeout to the old helpers, configure those on `FlumeClient` (and separately on auth for login and refresh).

PyFlumeNG preserves the old default of unread records in ascending order for notifications, usage alerts, and leaks. Pass `read=True` or `sort_direction="DESC"` to change those filters. For a single device's current leak status, use `client.get_leak(device_id)`; the API can return a status without an event ID.

## Replacing FlumeData

`FlumeData` cached seven scalar values and refreshed them with `update()`. `get_usage_summary()` returns the same seven totals as a typed `UsageSummary`, without maintaining a polling object:

```python
from datetime import timedelta

summary = client.get_usage_summary(
    device_id,
    device_tz="America/Los_Angeles",
    scan_interval=timedelta(minutes=5),
)
print(summary.current_interval, summary.today, summary.week_to_date)
```

The seven fields are `current_interval`, `today`, `week_to_date`, `month_to_date`, `last_60_min`, `last_24_hrs`, and `last_30_days`. All represent gallons; a field is `None` if Flume does not return exactly one summary sample. The client batches the usable windows into one query. Empty or reversed local windows return `None`. Pass your previous `scan_interval` as a positive whole number of minutes using `timedelta` to keep the same lookback for `current_interval`. The default is five minutes.

Each call fetches fresh results. Unlike the old `FlumeData.update()`, the new method does not cache readings, poll automatically, or impose a two-calls-per-minute delay. For custom query payloads, use `client.query()`; for bucketed samples, use `client.get_usage_history()`. `get_current_flow()` reports gallons per minute, **not** the `current_interval` volume. See [Usage queries](data.md) for examples.

## Other removed helpers

- `format_time()` and `format_start_today/week/month()`: use Python's `datetime` and `strftime("%Y-%m-%d %H:%M:%S")` for device-local time windows (weeks begin on Monday).
- `configure_logger()`: configure Python logging in your application.
- `flume_response_error()`: `FlumeClient` checks responses and raises `FlumeResponseError` or its subclasses. Import these exceptions from `pyflumeng`.
