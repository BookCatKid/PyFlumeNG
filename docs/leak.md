# Leak alerts

Use `FlumeClient.get_leak()` to read a device's current leak status:

```python
from pyflumeng import FlumeClient, PersonalAuth

client = FlumeClient(
    PersonalAuth("email", "password", "client_id", "client_secret")
)

leak = client.get_leak("sensor_device_id")
if leak is not None:
    print(leak.active)
```

Use a water-sensor ID from `list_devices()`. Flume may return `active=False` rather than an empty result when no leak is detected. `list_leaks(device_id)` follows pagination on the undocumented active leak route. For historical alerts classified as leaks, use the documented `client.list_usage_alerts(device_id=sensor_id, flume_leak=True)`. Both authentication modes support these reads.

## Leak history

With `PortalAuth`, use `get_latest_leak()` for the dashboard's latest event, even if it has ended. Use `list_leak_history()` to follow every page, sorted by start time descending. The `limit` controls the page size. Neither method requires a notification ID.

```python
latest = client.get_latest_leak(sensor_id)
if latest is not None:
    print(latest.start_datetime, latest.end_datetime, latest.gpm)
    recent = client.get_leak_usage(latest)
    whole = client.get_leak_usage(latest, whole=True)

for leak in client.list_leak_history(sensor_id, active=False, type="LEAK"):
    print(leak.id, leak.duration, leak.total_gallons)
```

The chart methods use the event's `recent_usage_query` and `whole_query` windows respectively. A missing window returns an empty list. Omit `type` to include every classification. For example, `BURST_PIPE` is a separate classification from `LEAK`.

Use `get_leak_finder(location_id)` for prechecks and guides grouped by indoor, outdoor and other sources. Use `list_leak_categories(location_id)` for a flat list that includes category IDs and precheck flags.
