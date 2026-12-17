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
