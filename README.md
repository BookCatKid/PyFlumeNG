# PyFlumeNG

Typed, synchronous Python client for Flume water monitors, supporting both the documented Personal API and the customer portal. Requires Python 3.11+.

```bash
pip install PyFlumeNG
```

## Getting started

Use `PersonalAuth` with credentials from Flume's API Access settings:

```python
from pyflumeng import FlumeClient, PersonalAuth

client = FlumeClient(
    PersonalAuth("email", "password", "client_id", "client_secret")
)

for device in client.list_devices():
    print(device.id, device.name)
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
for leak in client.list_leaks(sensor_id):
    print(leak.id, leak.active)

history = client.get_usage_history(
    sensor_id,
    "2026-12-01 00:00:00",
    "2026-12-02 00:00:00",
    "HR",
)
for sample in history:
    print(sample.datetime, sample.value)
```

`FlumeClient` provides typed models, automatic pagination, and batched device queries. Use `query()` for custom request payloads; use `get_usage_history()` for typed usage samples. The SDK does not schedule polling, calculate application-specific usage summaries, or cache device readings.

## Documentation

- [Authentication and token persistence](docs/auth.md)
- [Devices and current flow](docs/devices.md)
- [Usage queries](docs/data.md)
- [Leak alerts](docs/leak.md)
- [Notifications](docs/notifications.md)
- [Usage alerts and rules](docs/usage.md)
- [Client API and portal features](docs/client.md)
- [API reference](docs/api-reference.md)

The [examples](examples/README.md) include a command-line tool for managing portal usage-alert rules. Flume's undocumented portal endpoints may change independently of this library. Run `tox` to execute the tests and validation checks.
