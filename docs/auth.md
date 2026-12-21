# Authentication

`PersonalAuth` uses Flume's documented password grant and requires email, password, client ID, and client secret. `PortalAuth` uses the customer portal authorization-code flow and requires email and password. Both can perform ordinary user-scoped reads; only the Portal token can perform some portal-specific operations.

| | PersonalAuth | PortalAuth |
| --- | --- | --- |
| Credentials | Email, password, API client ID and secret | Email and password |
| API host | `api.flumewater.com` | `api.flumewater.com` |
| Refresh window | Two minutes before expiry | Five minutes before expiry |
| User-scoped reads | Yes | Yes |
| Portal-only writes | No | Yes |

```python
from pyflumeng import PersonalAuth, PortalAuth, FlumeClient

personal = PersonalAuth("email", "password", "client_id", "client_secret")
client = FlumeClient(personal)

portal = PortalAuth("email", "password")
portal_client = FlumeClient(portal)

print(client.list_notifications())
print(portal_client.list_notifications())
```

Construction authenticates immediately unless a valid `flume_token` is supplied. Do not repeat the login by calling `retrieve_token()` after construction. Both auth objects automatically refresh near expiry and coordinate concurrent refreshes.

Pass `recover_invalid_grant=True` to `PersonalAuth` or `PortalAuth` to try one fresh login when Flume explicitly rejects a refresh grant with HTTP 400 and `invalid_grant`. This works during setup and normal polling. Failed login attempts propagate to the caller. Timeouts, unrelated HTTP errors, and logout never trigger this fallback. The default is to raise `FlumeAuthError` for a rejected grant.

If the API returns HTTP 401 again after the client refreshes and retries, it raises
`FlumeUnauthorizedError`. Catch `FlumeAuthError` to handle rejected credentials or
`FlumeHTTPError` to inspect the final HTTP response. The client does not retry a
second time.

## Token persistence

If a saved token mapping has invalid fields or unreadable claims, `PersonalAuth` signs in with the supplied credentials. Use `on_token_change` to save the replacement. A malformed login response raises `FlumeResponseError` and is never saved.

Both auth modes accept `flume_token` and `on_token_change`. The callback receives a copy of each newly issued token pair after login or refresh and runs synchronously, so callers can persist rotated tokens before other requests proceed. Loading an unchanged token does not call it. A failed callback during refresh propagates its exception, and the pending token is offered again on the next authorization check.

If the callback fails during construction, fix the storage problem before trying again. If `PortalAuth` refreshed a saved token and Flume rejects the old refresh token, omit `flume_token` to sign in again. Signing in creates a new session and does not revoke the previous one.

```python
import json
import os
import tempfile
from pathlib import Path
from pyflumeng import PersonalAuth

path = Path("flume-token.json")

def persist_token(token):
    temporary = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    )
    try:
        with temporary:
            json.dump(token, temporary)
        os.replace(temporary.name, path)
    finally:
        Path(temporary.name).unlink(missing_ok=True)

auth = PersonalAuth(
    "email", "password", "client_id", "client_secret",
    flume_token=json.loads(path.read_text()) if path.exists() else None,
    on_token_change=persist_token,
)
```

If `PortalAuth.logout()` needs a fresh token to revoke the session, it calls `on_token_change` for that token only if revocation fails. After successful logout, remove the persisted credentials.

The [Personal API](https://flumetech.readme.io/docs/rate-limiting) allows 120 requests per hour. Each page and each additional batch counts as a request.

Personal API tokens have narrower scopes. Known portal-only mutations raise `FlumeCapabilityError` before sending a request when given `PersonalAuth`. Temporary service errors and invalid server token responses raise `FlumeResponseError` rather than being mislabeled as invalid credentials.

`FlumeClient.rate_limit` exposes the current service-advertised request limit, remaining count, reset time, and `Retry-After`. Do not assume a fixed rate-limit reset schedule.

Login, token refresh, and resource requests raise `FlumeRateLimitError` on
HTTP 429. Read `exc.retry_after` for the server's retry interval when supplied.
Authentication responses also update the shared rate-limit state. Use `client.rate_limit.to_dict()` to read all quota fields in one consistent snapshot.
