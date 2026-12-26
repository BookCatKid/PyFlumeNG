# Using PyFlumeNG with asyncio

`AsyncPersonalAuth` and `AsyncPortalAuth` accept the same credentials as the
[synchronous clients](auth.md). Construction performs no I/O. The first API call
loads or obtains credentials. To validate them earlier, await `auth.ensure_valid()`.

## Session ownership

Pass an existing aiohttp session to the auth constructor. For example, a Home
Assistant integration can reuse its shared session and a legacy token file.

```python
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pyflumeng import AsyncFlumeClient, AsyncPersonalAuth

async def load_devices(hass, username, password, client_id, client_secret, path):
    auth = AsyncPersonalAuth(
        username, password, client_id, client_secret,
        http_session=async_get_clientsession(hass),
        flume_token_file=path,
        recover_invalid_grant=True,
    )
    async with AsyncFlumeClient(auth) as client:
        return await client.list_devices()
```

For ongoing polling, keep one client per account. Closing the client leaves an
injected session open. Without an injected session the auth object creates a
private session on demand. Use an async context manager or await `client.close()`
when finished. Closing a session does not revoke credentials. To revoke a portal
session explicitly, await `auth.logout()` before closing.

## Methods

Await the network methods listed under [FlumeClient](api-reference.md#flumeclient).
The pure `build_notification_usage_query()` helper stays synchronous.
List methods cap the total number of results at `limit` when supplied.
The `iter_pages()` async iterator uses `limit` as a page size instead.

```python
from pyflumeng import Device

async def device_pages(client):
    await client.auth.ensure_valid()
    path = f"/users/{client.auth.user_id}/devices"
    async for page in client.iter_pages(path, model=Device):
        yield page.data
```

The low-level async transport accepts `headers`, `timeout` (seconds or
`aiohttp.ClientTimeout`) and `proxy`. Pass `params`, `json` or `data` for request
content. Async byte streams cannot be replayed after a 401. Requests-specific
hooks and transport options do not apply. `await client.raw_response(...)`
returns an aiohttp response with the body buffered. HTTP errors retain the
status, headers and response body. Transport failures use aiohttp exceptions.

## Token storage

The default is in memory. Personal API clients can opt into
`flume_token_file=path`. Use one file per account and API client. Concurrent
async clients sharing a file must run on the same event loop. Mixing a live
synchronous client or another event loop with that path raises `ValueError`.
Closing the session leaves the auth reusable. The file stays bound to its
event loop until all auth instances sharing it are released.
Separate processes require external coordination. File access runs off the
event loop. To publish a separately validated login, await
`auth.save_token_file(path)` on a Personal auth instance without automatic storage.

For caller-managed storage, pass a token mapping as `flume_token` and an
async function as `on_token_change`. The callback receives a copy and must
complete before the token can be used. If persistence fails, the next
authorization check retries it. Avoid calling the same auth object from that
callback.

Cancellation waits for an in-flight grant and its persistence to finish,
including an explicit `save_token_file()` call. If the operation fails, its
error takes precedence over cancellation. Retry a failed explicit save with
the same auth instance before discarding it.

## Maintaining the async API

Edit resource methods in `pyflumeng/client.py`, then run
`python scripts/generate_async_client.py` with Black installed. The generator
adds awaits and async pagination to the endpoint source. The async HTTP transport
and auth flows are maintained separately. Tox checks the generated file and the
typed API on each supported Python version.
