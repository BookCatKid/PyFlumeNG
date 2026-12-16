# PyFlumeNG

Typed, synchronous Python client for Flume water monitors, supporting both the documented Personal API and the customer portal. Requires Python 3.11+.

```bash
pip install PyFlumeNG
```

Upgrading from 1.0.0? See the [1.0.1 migration guide](docs/migrating-from-pyflume.md#upgrading-from-pyflumeng-100) for changes to the public API.

## Getting started

Use `PersonalAuth` with credentials from Flume's API Access settings:

```python
from pyflumeng import FlumeClient, PersonalAuth

client = FlumeClient(
    PersonalAuth("email", "password", "client_id", "client_secret")
)

for device in client.list_devices():
    print(device.id, device.product)
```

For customer-portal features such as Do Not Alert schedules, use `PortalAuth` instead:

```python
from pyflumeng import FlumeClient, PortalAuth

client = FlumeClient(PortalAuth("email", "password"))
schedules = client.list_do_not_alert_schedules("sensor_device_id")
for schedule in schedules:
    print(schedule.name)
```

Both authentication modes support ordinary device, notification, leak, and usage reads. Authentication and token refresh are handled automatically. See the [authentication guide](docs/auth.md) for token persistence and portal-only operations.

## Common operations

With an authenticated `client` and a sensor ID from `list_devices()`, you can read notifications, active leaks, and historical usage:

```python
for notification in client.list_notifications():
    print(notification.id)

sensor_id = "sensor_device_id"
summary = client.get_usage_summary(sensor_id)
print(summary.today, summary.week_to_date)

leak = client.get_leak(sensor_id)
if leak is not None:
    print(leak.active)

history = client.get_usage_history(
    sensor_id,
    "2026-12-01 00:00:00",
    "2026-12-02 00:00:00",
    "HR",
)
for sample in history:
    print(sample.datetime, sample.value)
```

For repeated polling, pass the sensor's timezone to `get_usage_summary(sensor_id, device_tz=...)` to skip the extra device lookup. Supply it explicitly if the location has no timezone.

`FlumeClient` provides typed models, automatic pagination, and batched device queries. Use `query()` for custom request payloads; use `get_usage_history()` for typed usage samples.

## Documentation

- [Migrating from PyFlume](docs/migrating-from-pyflume.md)
- [Authentication and token persistence](docs/auth.md)
- [Devices and current flow](docs/devices.md)
- [Usage queries](docs/data.md)
- [Leak alerts](docs/leak.md)
- [Notifications](docs/notifications.md)
- [Usage alerts and rules](docs/usage.md)
- [Client API and portal features](docs/client.md)
- [API reference](docs/api-reference.md)
- [Examples](examples/README.md)

## Development

Run `tox` to execute the tests and validation checks.
