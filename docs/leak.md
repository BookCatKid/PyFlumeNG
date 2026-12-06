# Leak alerts

Use `FlumeClient.list_leaks()` to retrieve unread active leaks for a device:

```python
from pyflumeng import FlumeClient, PersonalAuth

client = FlumeClient(
    PersonalAuth("email", "password", "client_id", "client_secret")
)

for leak in client.list_leaks("sensor_device_id"):
    print(leak.id, leak.active)
```

Use a water-sensor ID from `list_devices()`. `list_leaks()` returns a `list[Leak]`, follows pagination, and accepts Flume's query filters such as `read=True` and `sort_direction="DESC"`. It returns an empty list when no active leaks are reported. Use `get_leak(device_id, leak_id)` to read a particular leak. Both authentication modes support these reads.
