# PyFlumeNG

Typed synchronous and asynchronous Python clients for Flume water monitors, supporting both the documented Personal API and the customer portal. Requires Python 3.11+.

```bash
pip install PyFlumeNG
```

Moving from `pyflume`? See [Migrating from PyFlume](docs/migrating-from-pyflume.md).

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

## Async usage

```python
from pyflumeng import AsyncFlumeClient, AsyncPersonalAuth

async def devices(email, password, client_id, client_secret):
    auth = AsyncPersonalAuth(email, password, client_id, client_secret)
    async with AsyncFlumeClient(auth) as client:
        return await client.list_devices()
```

Use `AsyncPortalAuth` for the portal. Both auth classes accept an existing
`aiohttp.ClientSession` via `http_session=`. See [async usage](docs/async.md)
for session ownership, pagination and credential storage.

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
