# Migrating from PyFlume

PyFlumeNG replaces PyFlume's separate resource helpers with `FlumeClient`. Install `PyFlumeNG` and import from `pyflumeng` instead of `pyflume`.

## Replacing the old helpers

| PyFlume | PyFlumeNG |
| --- | --- |
| `FlumeAuth(...)` | `PersonalAuth(...)` |
| `FlumeDeviceList(auth).device_list` | `client.list_devices()` |
| `FlumeLeakList(auth, device_id).leak_alert_list` | `client.list_leaks(device_id)` |
| `FlumeNotificationList(auth).notification_list` | `client.list_notifications(read=False)` |
| `FlumeUsageAlertList(auth).usage_alert_list` | `client.list_usage_alerts(read=False)` |
| `FlumeData(...).values` and `.update()` | `client.get_usage_history()`, `client.get_current_flow()`, or `client.query()`; see below |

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

The old helper classes fetched their initial results during construction. The new `list_*()` methods fetch results when called, follow pagination automatically, and return typed models. Model fields are available as attributes (such as `leak.active`) or mapping keys (such as `leak["active"]`).

PyFlume filtered notifications and usage alerts to unread records by default. Pass `read=False` to the new list methods to retain that behavior. `list_leaks()` already defaults to `read=False` and ascending order. For a single device's current leak status, use `client.get_leak(device_id)`; the API can return a status without an event ID.

## Replacing FlumeData

`FlumeData` held a cached dictionary of scalar readings and offered `update()` to fetch them again. PyFlumeNG does not provide an automatic polling object or a drop-in replacement for `.values`. Request the data you need directly:

```python
samples = client.get_usage_history(
    device_id,
    "2026-12-01 00:00:00",
    "2026-12-02 00:00:00",
    "HR",
)
for sample in samples:
    print(sample.datetime, sample.value)

flow = client.get_current_flow(device_id)
```

Use `client.query(device_id, payload)` when you need custom Flume queries or multiple results in one request. Call the relevant method again when you need fresh readings. See [Usage queries](data.md) for the query format.

PyFlume's `utils.py` helpers are not part of the new public API. Import error classes such as `FlumeResponseError` from `pyflumeng`; handle application-specific time formatting in your own code.
