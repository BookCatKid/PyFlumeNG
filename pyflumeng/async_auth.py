"""Asynchronous Flume authentication with caller-owned or private aiohttp sessions."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from math import ceil
from pathlib import Path
from time import monotonic
from types import TracebackType
from typing import Self, TypeVar
from uuid import uuid4

from aiohttp import ClientError, ClientSession, ClientTimeout

from ._http import USER_AGENT, BufferedResponse
from ._token_file import TokenFile, token_file
from .auth import (
    PersonalAuth,
    PortalAuth,
    _check_auth_response,
    _InvalidGrant,
    _portal_code,
    _response_token,
    _token_claims,
    _validated_token,
)
from .constants import (
    DEFAULT_TIMEOUT,
    PORTAL_API_URL,
    PORTAL_CLIENT_ID,
    PORTAL_OAUTH_AUTHORIZE_URL,
    PORTAL_OAUTH_TOKEN_URL,
    PORTAL_REDIRECT_URI,
    URL_OAUTH_TOKEN,
)
from .errors import FlumeAuthError, FlumeRateLimitError, FlumeResponseError
from .rate_limit import RateLimitState
from .types import FlumeToken, JSONDict, ResourceId

TokenCallback = Callable[[FlumeToken], Awaitable[None]]
_T = TypeVar("_T")


async def _finish(operation: Coroutine[object, object, _T]) -> _T:
    """Keep a single-use grant and its persistence inside the lock on cancellation."""
    task = asyncio.create_task(operation)
    done = asyncio.gather(task, return_exceptions=True)
    try:
        await asyncio.shield(done)
    except asyncio.CancelledError:
        # Repeated cancellation must not interrupt a grant or hide a failed write.
        while not done.done():
            try:
                await asyncio.shield(done)
            except asyncio.CancelledError:
                continue
        task.result()
        raise
    return task.result()


def _headers(
    session: ClientSession, headers: Mapping[str, str] | None = None
) -> dict[str, str]:
    result = dict(headers or {})
    agent = session.headers.get("User-Agent", "")
    for key in tuple(result):
        if key.lower() == "user-agent":
            agent = result.pop(key)
    result["User-Agent"] = f"{USER_AGENT} {agent}".rstrip()
    return result


class _AsyncAuth:
    _window: int
    capabilities: frozenset[str]

    def __init__(
        self,
        username: str,
        password: str,
        flume_token: Mapping[str, object] | None,
        http_session: ClientSession | None,
        timeout: float,
        on_token_change: TokenCallback | None,
        recover_invalid_grant: bool,
        quota: int,
        path: str | Path | None = None,
    ) -> None:
        self._username = username
        self._password = password
        self._session = http_session
        self._owns_session = http_session is None
        self._timeout = ClientTimeout(total=timeout)
        self._callback = on_token_change
        self._recover = recover_invalid_grant
        self._lock = asyncio.Lock()
        self._path = path
        self._store: TokenFile | None = None
        self._initial = flume_token
        self._logged_out = False
        self._pending: FlumeToken | None = None
        self._token: FlumeToken | None = None
        self._expires = 0.0
        self._retry_at: dict[str, float] = {}
        self.user_id: ResourceId | None = None
        self.rate_limit = RateLimitState(quota)

    @property
    def token(self) -> FlumeToken | None:
        """Current credentials, or None before authentication or after logout."""
        return self._token

    @property
    def authorization_header(self) -> dict[str, str]:
        if self._token is None:
            raise FlumeAuthError("Flume session is not authenticated.")
        return {"Authorization": "Bearer " + self._token["access_token"]}

    @property
    def session(self) -> ClientSession:
        """Create a private session lazily inside the running event loop."""
        if self._session is None:
            self._session = ClientSession()
        return self._session

    async def close(self) -> None:
        """Close the owned session. A reusable auth keeps its token-file binding."""
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    async def _send(
        self,
        url: str,
        message: str,
        *,
        method: str = "POST",
        params: Mapping[str, str] | None = None,
        data: Mapping[str, str] | None = None,
        json: Mapping[str, object] | None = None,
        headers: Mapping[str, str] | None = None,
        expected: tuple[int, ...] = (200,),
    ) -> BufferedResponse:
        # Check inside the auth lock so queued grants respect Retry-After.
        if (remaining := self._retry_at.get(url, 0) - monotonic()) > 0:
            raise FlumeRateLimitError(
                "Flume authentication rate limit exceeded",
                BufferedResponse(429, {"Retry-After": str(ceil(remaining))}, b""),
            )
        async with self.session.request(
            method,
            url,
            params=params,
            data=data,
            json=json,
            headers=_headers(self.session, headers),
            timeout=self._timeout,
            allow_redirects=False,
            raise_for_status=False,
        ) as response:
            result = BufferedResponse(
                response.status, response.headers, await response.read()
            )
        try:
            _check_auth_response(result, self.rate_limit, message, expected)
        except FlumeRateLimitError as err:
            if (delay := err.retry_after_seconds) is not None:
                self._retry_at[url] = monotonic() + delay
            raise
        return result

    def _load(self, token: Mapping[str, object]) -> None:
        validated = _validated_token(token)
        claims = _token_claims(validated)
        if self.user_id is not None and str(self.user_id) != str(claims["user_id"]):
            raise FlumeAuthError("Replacement token belongs to a different account.")
        self._token = validated
        self.user_id = claims["user_id"]
        self._expires = claims["exp"]

    async def _persist(self) -> None:
        if self._pending is not None and self._callback is not None:
            await self._callback(self._pending.copy())
            self._pending = None

    async def _accept(self, token: FlumeToken, *, notify: bool = True) -> None:
        previous = self._token
        self._load(token)
        self._logged_out = False
        self._initial = None
        if previous == token:
            return
        if self._store is not None:
            await asyncio.to_thread(self._store.save, token)
        elif self._callback is not None:
            self._pending = token.copy()
            if notify:
                await self._persist()

    async def _login(self) -> FlumeToken:
        raise NotImplementedError

    async def _rotate(self, refresh_token: str) -> FlumeToken:
        raise NotImplementedError

    async def _update(self, *, login: bool = False, force: bool = False) -> None:
        await self._persist()
        if login:
            await self._accept(await self._login())
            return
        if self._logged_out:
            raise FlumeAuthError("Flume portal session is not authenticated.")
        if self._store is not None:
            if self._token is None:
                self._initial = await asyncio.to_thread(self._store.load)
            else:
                if self._store.dirty:
                    await asyncio.to_thread(self._store.flush)
                if self._store.latest is not None and self._store.latest != self._token:
                    if (
                        self._store.latest["access_token"]
                        != self._token["access_token"]
                    ):
                        force = False
                    self._load(self._store.latest)
        if self._initial is not None:
            try:
                self._load(self._initial)
                if self._store is not None and self._token is not None:
                    self._store.latest = self._token.copy()
            except FlumeResponseError:
                if not isinstance(self, AsyncPersonalAuth):
                    raise
            self._initial = None
        if (
            self._token is not None
            and not force
            and self._expires > time.time() + self._window
        ):
            return
        refresh = self._token.get("refresh_token") if self._token else None
        if refresh:
            try:
                token = await self._rotate(refresh)
            except _InvalidGrant:
                if not self._recover:
                    raise
            else:
                try:
                    await self._accept(token)
                except FlumeAuthError:
                    raise
                except FlumeResponseError:
                    if (
                        not isinstance(self, AsyncPersonalAuth)
                        or self._pending is not None
                    ):
                        raise
                else:
                    return
        await self._accept(await self._login())

    async def _authorize(
        self,
        *,
        login: bool = False,
        force: bool = False,
        rejected: FlumeToken | None = None,
    ) -> None:
        async with self._lock:
            if rejected is not None and (
                self._token is None
                or self._token["access_token"] != rejected["access_token"]
            ):
                return
            if (
                not force
                and not login
                and self._pending is None
                and self._token is not None
                and self._expires > time.time() + self._window
                and (
                    self._store is None
                    or (
                        not self._store.async_lock.locked()
                        and not self._store.dirty
                        and self._store.latest == self._token
                    )
                )
            ):
                return
            if self._path is not None and self._store is None:
                self._store = await asyncio.to_thread(
                    token_file, self._path, asyncio.get_running_loop()
                )
            if self._store is not None:
                async with self._store.async_lock:
                    await _finish(self._update(login=login, force=force))
            else:
                await _finish(self._update(login=login, force=force))

    async def ensure_valid(self) -> None:
        """Authenticate lazily and renew an expiring token once."""
        await self._authorize()

    async def retrieve_token(self) -> None:
        """Perform a fresh login even when a cached token is available."""
        await self._authorize(login=True)

    async def refresh_token(self) -> None:
        """Exchange the current refresh token, or log in if missing."""
        await self._authorize(force=True)

    async def refresh(self) -> None:
        await self.refresh_token()


class AsyncPersonalAuth(_AsyncAuth):
    """Personal API password and refresh grants with optional JSON storage."""

    capabilities = PersonalAuth.capabilities
    _window = 120

    def __init__(
        self,
        username: str,
        password: str,
        client_id: str,
        client_secret: str,
        flume_token: Mapping[str, object] | None = None,
        http_session: ClientSession | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        on_token_change: TokenCallback | None = None,
        recover_invalid_grant: bool = False,
        *,
        flume_token_file: str | Path | None = None,
    ) -> None:
        if flume_token_file is not None and (
            flume_token is not None or on_token_change is not None
        ):
            raise ValueError(
                "Use flume_token_file without flume_token or on_token_change"
            )
        super().__init__(
            username,
            password,
            flume_token,
            http_session,
            timeout,
            on_token_change,
            recover_invalid_grant,
            120,
            flume_token_file,
        )
        self._client = {"client_id": client_id, "client_secret": client_secret}

    async def _login(self) -> FlumeToken:
        return _response_token(
            await self._send(
                URL_OAUTH_TOKEN,
                "Can't get personal token",
                json={
                    **self._client,
                    "username": self._username,
                    "password": self._password,
                    "grant_type": "password",
                },
            )
        )

    async def _rotate(self, refresh_token: str) -> FlumeToken:
        return _response_token(
            await self._send(
                URL_OAUTH_TOKEN,
                "Can't refresh personal token",
                json={
                    **self._client,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )
        )

    async def save_token_file(self, path: str | Path) -> None:
        """Publish a separately validated login without changing its storage policy."""
        if self._path is not None:
            raise ValueError("Automatic token storage is already enabled")
        store = await asyncio.to_thread(token_file, path, asyncio.get_running_loop())

        async def validate_and_save() -> None:
            await self._update()
            assert self._token is not None
            async with store.async_lock:
                await asyncio.to_thread(store.replace, self._token)

        async with self._lock:
            await _finish(validate_and_save())


class AsyncPortalAuth(_AsyncAuth):
    """Portal authorization code flow, token renewal and revocation."""

    capabilities = PortalAuth.capabilities
    _window = 300

    def __init__(
        self,
        username: str,
        password: str,
        flume_token: Mapping[str, object] | None = None,
        http_session: ClientSession | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        on_token_change: TokenCallback | None = None,
        *,
        recover_invalid_grant: bool = False,
    ) -> None:
        super().__init__(
            username,
            password,
            flume_token,
            http_session,
            timeout,
            on_token_change,
            recover_invalid_grant,
            72000,
        )

    async def _login(self) -> FlumeToken:
        params = {
            "client_id": PORTAL_CLIENT_ID,
            "redirect_uri": PORTAL_REDIRECT_URI,
            "response_type": "code",
            "state": uuid4().hex,
        }
        await self._send(
            PORTAL_API_URL + "/account/login",
            "Can't open portal login",
            method="GET",
            params=params,
        )
        response = await self._send(
            PORTAL_OAUTH_AUTHORIZE_URL,
            "Can't authorize portal user",
            data={**params, "username": self._username, "password": self._password},
            expected=(301, 302, 303, 307, 308),
        )
        code = _portal_code(response.headers.get("Location"), params["state"])
        return _response_token(
            await self._send(
                PORTAL_OAUTH_TOKEN_URL,
                "Can't get portal token",
                json={
                    "client_id": PORTAL_CLIENT_ID,
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": PORTAL_REDIRECT_URI,
                },
            )
        )

    async def _rotate(self, refresh_token: str) -> FlumeToken:
        response = await self._send(
            PORTAL_OAUTH_TOKEN_URL,
            "Can't refresh portal token",
            data={
                "grant_type": "refresh_token",
                "client_id": PORTAL_CLIENT_ID,
                "refresh_token": refresh_token,
            },
        )
        token = _response_token(response)
        token.setdefault("refresh_token", refresh_token)
        return token

    async def logout(self) -> JSONDict:
        """Revoke the portal session and forget its credentials."""
        async with self._lock:
            return await _finish(self._logout())

    async def _logout(self) -> JSONDict:
        if self._initial is not None:
            self._load(self._initial)
            self._initial = None
        refresh = self._token.get("refresh_token") if self._token else None
        result: object = {}
        if refresh:
            if self._expires <= time.time() + self._window:
                rotated = await self._rotate(refresh)
                await self._accept(rotated, notify=False)
                refresh = rotated["refresh_token"]
            try:
                response = await self._send(
                    PORTAL_API_URL + "/oauth/logout",
                    "Can't log out of portal",
                    json={"refresh_token": refresh},
                    headers=self.authorization_header,
                )
            except (ClientError, TimeoutError, FlumeResponseError):
                await self._persist()
                raise
            try:
                result = response.json()
            except ValueError:
                pass
        self._logged_out = True
        self._token = self._pending = None
        self.user_id = None
        return result if isinstance(result, dict) else {}
