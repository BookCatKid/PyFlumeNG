# Migrating from PyFlume

Replace the `PyFlume` dependency with `PyFlumeNG` and change imports from
`pyflume` to `pyflumeng`. PyFlumeNG requires Python 3.11 or newer. This guide
covers upstream PyFlume 0.6.5 (used by Home Assistant) and 0.8.7.

## Authentication and token storage

Replace `FlumeAuth` with `PersonalAuth`. Keep your existing Flume email,
password, client ID and client secret. Create one client and reuse it across polls.

```python
from pyflumeng import FlumeClient, PersonalAuth

auth = PersonalAuth(username, password, client_id, client_secret)
client = FlumeClient(auth)
```

- **PyFlume 0.6.5** accepts a file path as the fifth argument. Pass the same
  path as `flume_token_file=path` to keep the existing JSON cache. PyFlumeNG
  reserves the fifth positional argument for a token mapping and writes no
  file by default. See [token storage](auth.md#token-persistence).
- **PyFlume 0.8.7** already accepts a token mapping. Keep passing it as
  `flume_token=` and use the callback to persist each new token.
- Without a saved token, construction signs in immediately. Requests check
  expiry automatically. Remove manual login and token verification calls.
  The callback runs synchronously and can run during construction.
- If you supply a Requests session or timeout, pass it to both `PersonalAuth`
  and `FlumeClient` for consistent login and data request settings.

## Replacing the old helpers

| PyFlume | PyFlumeNG |
| --- | --- |
| `FlumeDeviceList(auth).device_list` or `get_devices()` | `client.list_devices()` |
| `FlumeNotificationList(auth).notification_list` or `get_notifications()` | `client.list_notifications()` |
| `FlumeData(...).values` | `summary.to_dict()` after calling `client.get_usage_summary(...)` |
| `FlumeData.update()` or `update_force()` | Call `client.get_usage_summary(...)` again and keep the result |
| `FlumeLeakList(auth, device_id).leak_alert_list` or `get_leaks()` (0.8.7) | `client.list_leaks(device_id)` |
| `FlumeUsageAlertList(auth).usage_alert_list` or `get_usage_alerts()` (0.8.7) | `client.list_usage_alerts()` |
| `get_next_notifications()` or `get_next_usage_alerts()` (0.8.7) | Remove the page loop. Omit `limit` to fetch all pages. |

List methods return typed models. Use `device.connected` or `device["connected"]`
for a returned field. Use `device.get("connected")` when it might be absent.
For JSON output, call `to_dict()` on each model to convert nested resources too.
List methods stop after `limit` matching items across pages. Pass a non-negative
integer or omit it to retrieve all matches. For manual pagination, `iter_pages()`
uses the `limit` in its parameters as the page size.

## Replacing FlumeData

PyFlumeNG returns a fresh `UsageSummary` on each call. Schedule your own
refreshes and pass the previous `scan_interval` as a positive whole number
of minutes using `timedelta`. The default is five minutes.

### Home Assistant polling

The example below assumes the client above. Discover sensors once and keep
their location timezones so each refresh can skip the device lookup.

```python
from datetime import timedelta

devices = client.list_devices()
sensors = [device for device in devices if device.type == 2]


def refresh_usage(sensor):
    return client.get_usage_summary(
        sensor.id,
        device_tz=sensor.location.tz if sensor.location else None,
        scan_interval=timedelta(minutes=1),
    ).to_dict()


def refresh_notifications():
    return [
        item.to_dict()
        for item in client.list_notifications(read=None, sort_direction="DESC", limit=50)
    ]
```

Call `refresh_usage(sensor)` once per minute for each sensor and refresh
notifications separately every five minutes. For Home Assistant, use [the async client](async.md) with its shared HTTP session.
Run any remaining synchronous calls in Home Assistant's executor. Refresh `client.list_devices()` for connectivity
and battery updates. Keep bridges (type 1) for connectivity and query water
usage only for sensors (type 2). If the location has no timezone, supply the
device's IANA timezone explicitly. Passing `None` requests a fresh lookup.

The [Personal API limit](https://flumetech.readme.io/docs/rate-limiting) is
120 requests per hour. Two sensors polled every minute already consume that
budget before notifications, device refreshes or extra pages. Allow room for
those calls when choosing the polling interval and usage lookback.

The seven gallon totals are `current_interval`, `today`, `week_to_date`,
`month_to_date`, `last_60_min`, `last_24_hrs`, and `last_30_days`. Preserve
`None` as unknown when a window has no usable result, including at midnight
or during a clock rollback. `get_current_flow()` reports gallons per minute.
It cannot replace the volume consumed during `current_interval`.

For a custom `query_payload`, use `client.query(device_id, payload)` and read
the samples from the first result by request ID. For history, appliance types
or different units, see [Usage queries](data.md).

## Notifications and leaks

PyFlumeNG defaults to unread notifications in ascending order. The polling example
requests the newest 50. Omit `limit` to include older alerts. Pass `read=True`
for read notifications or `read=None` for both. Home Assistant needs both so
reading an alert in the app does not clear the corresponding leak or high-flow
sensor. Keep matching `device_id` and `extra.event_rule_name` on the returned
notifications.

For current leak status, use `client.get_leak(device_id)`. A status can have
`active=False` and no event ID. For historical Smart Leak alerts, use
`client.list_usage_alerts(device_id=device_id, flume_leak=True)`. Usage alerts
and active leak status have no documented read filter.

## Errors and utilities

- Import `FlumeAuthError`, `FlumeRateLimitError` and `FlumeResponseError` from
  `pyflumeng`. Catch the specific exceptions before `FlumeResponseError`.
  Handle Requests transport errors separately. Remove manual
  `flume_response_error()` calls.
- Replace `format_time()` and the `format_start_*` helpers with device-local
  datetimes formatted using `strftime("%Y-%m-%d %H:%M:%S")` for custom water
  queries. Summary windows are calculated automatically. Weeks start on Monday.
- Replace `configure_logger()` with your application's Python logging setup.
