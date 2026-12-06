# Devices

`FlumeClient.list_devices()` returns typed `Device` models and follows pagination automatically. You can also look up an individual device and read its current flow:

```python
from pyflumeng import FlumeClient, PersonalAuth

client = FlumeClient(
    PersonalAuth("email", "password", "client_id", "client_secret")
)

for device in client.list_devices():
    print(device.id, device.name)

sensor_id = "sensor_device_id"
details = client.get_device(sensor_id)
flow = client.get_current_flow(sensor_id)
if details is not None:
    print(details.to_dict())
if flow is not None:
    print(flow.gpm)
```

`list_devices()` includes each device's user and location information by default, matching Flume's original device-list API. Pass `user=False` or `location=False` to omit either expansion. Both `PersonalAuth` and `PortalAuth` support these reads. Typed models expose known fields as attributes and preserve additional fields returned by Flume; use `to_dict()` for a plain dictionary. For portal-only device features such as usage spans, see the [client guide](client.md).
