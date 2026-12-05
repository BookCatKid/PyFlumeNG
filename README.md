# PyFlumeNG

Synchronous typed Python client for Flume's documented Personal API and customer-portal API. Requires Python 3.11+.

```bash
pip install PyFlumeNG
```

## Authentication

Use `PersonalAuth` with credentials generated in Flume's API Access settings:

```python
from pyflumeng import FlumeClient, PersonalAuth

auth = PersonalAuth("email", "password", "client_id", "client_secret")
client = FlumeClient(auth)
devices = client.list_devices()
```

For customer-portal capabilities (including rules, budgets, schedules, and subscriptions), use `PortalAuth`:

```python
from pyflumeng import FlumeClient, PortalAuth

client = FlumeClient(PortalAuth("email", "password"))
rules = client.list_usage_alert_rules("device_id")
```

Both auth modes work with normal user-scoped reads. Authentication happens during construction; do not call `retrieve_token()` again afterward. Both auth constructors accept `flume_token` to restore a token pair and `on_token_change` for persistent storage. See [Authentication](docs/auth.md).

## Client API

`FlumeClient` has one method per operation, irrespective of auth mode. `list_*` methods return lists; individual `get_*` methods return a model or `None`. `list_leaks()` returns every active leak. Models implement `MutableMapping`, expose typed attributes for known fields, preserve unknown API fields, and serialize to JSON-compatible values through `to_dict()`.

```python
client.list_devices()
client.list_notifications()
client.list_leaks("device_id")
client.get_current_flow("device_id")
```

`query()` automatically batches more than ten device queries. `request()` returns an unparsed API envelope, `response()` returns a typed envelope, and `raw_response()` returns the underlying Requests response. `client.rate_limit` tracks server-provided quota headers.

See the [Client guide](docs/client.md), [Notifications](docs/notifications.md), [Usage alerts](docs/usage.md), and [API reference](docs/api-reference.md).

## Usage snapshots

The distinct `FlumeData` helper computes common usage windows. It never makes a network request during construction. Call `update()` to collect a snapshot:

```python
from pyflumeng import FlumeData

usage = FlumeData(auth, "device_id", "America/Los_Angeles")
usage.update()
print(usage.values["today"])
```

See [Usage snapshots](docs/data.md).

## Errors and compatibility

Catch `FlumeError` for library errors; `FlumeAuthError` for invalid credentials, `FlumeHTTPError` for failed API requests, `FlumeRateLimitError` for HTTP 429, and `FlumeResponseError` for malformed responses. These exceptions are available at the package root.

The public Python API is versioned by PyFlumeNG. Flume's servers and undocumented Portal endpoints may change independently; see the [changelog](CHANGELOG.md).

The [examples](examples/README.md) include explicit Portal rule management. Run `tox` to execute tests, formatting, type checking, and documentation validation.
