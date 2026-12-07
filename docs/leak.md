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

Use a water-sensor ID from `list_devices()`. Flume may return `active=False` rather than an empty result when no leak is detected. `list_leaks(device_id)` retrieves unread status records by default (`read=False`) and follows pagination. Pass `read=True` for read records or `sort_direction="DESC"` to reverse the order. Both authentication modes support these reads.
