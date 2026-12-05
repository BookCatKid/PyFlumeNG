# Usage snapshots

`FlumeData` computes common device usage windows. Unlike authentication, creating a `FlumeData` instance does not contact Flume.

```python
from datetime import timedelta
from pyflumeng import FlumeData, PersonalAuth

auth = PersonalAuth("email", "password", "client_id", "client_secret")
snapshot = FlumeData(auth, "device_id", "America/Los_Angeles", lookback=timedelta(minutes=60))
snapshot.update()
print(snapshot.values)
print(snapshot.samples)
```

`values` maps request IDs to numeric values or `None`; `samples` contains all returned sample rows. The standard windows are `current_interval`, `today`, `week_to_date`, `month_to_date`, `last_60_min`, `last_24_hrs`, and `last_30_days`. Default units are `GALLONS`; `LITERS`, `CUBIC_FEET`, and `CUBIC_METERS` are supported.

For custom queries, pass `query_payload` or call `FlumeData.generate_api_query_payload()` and customize its result. A custom payload is sent unchanged; `lookback` and `units` do not override it. `FlumeClient.query()` automatically divides payloads longer than ten queries and combines their results.
