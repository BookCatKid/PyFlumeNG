# Devices

`FlumeClient.list_devices()` returns typed `Device` models and follows pagination automatically. You can also look up an individual device and read its current flow:

```python
from pyflumeng import FlumeClient, PersonalAuth

client = FlumeClient(
    PersonalAuth("email", "password", "client_id", "client_secret")
)

for device in client.list_devices():
    print(device.id, device.product)

sensor_id = "sensor_device_id"
details = client.get_device(sensor_id)
flow = client.get_current_flow(sensor_id)
if details is not None:
    print(details.to_dict())
if flow is not None:
    print(flow.gpm)
```

For usage spans and other portal features, see the [client guide](client.md).
