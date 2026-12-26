"""Native aiohttp transport shared by asynchronous Flume endpoints."""

from collections.abc import AsyncIterable, Mapping
from types import TracebackType
from typing import Self, TypedDict, Unpack
from urllib.parse import urljoin

from aiohttp import ClientResponse, ClientTimeout

from ._http import BufferedResponse
from .async_auth import AsyncPersonalAuth, AsyncPortalAuth, _headers
from .client import _origin
from .constants import API_BASE_URL, DEFAULT_TIMEOUT, PORTAL_API_URL
from .errors import (
    FlumeHTTPError,
    FlumeRateLimitError,
    FlumeResponseError,
    FlumeUnauthorizedError,
)
from .types import JSONDict, JSONValue, RequestParams

Body = str | bytes | Mapping[str, str] | AsyncIterable[bytes]


class TransportOptions(TypedDict, total=False):
    headers: Mapping[str, str]
    timeout: float | ClientTimeout
    proxy: str | None


class RequestOptions(TransportOptions, total=False):
    params: RequestParams | None
    json: JSONValue
    data: Body | None


def _params(params: RequestParams | None) -> list[tuple[str, str]]:
    pairs = []
    for key, value in (params or {}).items():
        if value is None:
            continue
        values = [value] if isinstance(value, (str, int, float)) else value
        for item in values:
            pairs.append(
                (key, str(item).lower() if isinstance(item, bool) else str(item))
            )
    return pairs


class AsyncTransport:
    """Reuse the authentication session for all API requests."""

    def __init__(
        self,
        auth: AsyncPersonalAuth | AsyncPortalAuth,
        *,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT
    ) -> None:
        self.auth = auth
        self.base_url = (
            base_url
            or (PORTAL_API_URL if isinstance(auth, AsyncPortalAuth) else API_BASE_URL)
        ).rstrip("/")
        self.timeout = timeout
        self.rate_limit = auth.rate_limit
        self.last_response: ClientResponse | None = None

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    async def close(self) -> None:
        """Close a private session while leaving injected sessions open."""
        await self.auth.close()

    async def request(
        self,
        method: str,
        path: str,
        params: RequestParams | None = None,
        json: JSONValue = None,
        data: Body | None = None,
        **kwargs: Unpack[TransportOptions]
    ) -> JSONDict:
        """Return the complete response envelope after at most one 401 retry."""
        return (
            await self._request(
                method, path, params=params, json=json, data=data, **kwargs
            )
        )[0]

    async def raw_response(
        self, method: str, path: str, **kwargs: Unpack[RequestOptions]
    ) -> ClientResponse:
        """Return the aiohttp response with the body buffered and connection released."""
        return (await self._request(method, path, **kwargs))[1]

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: RequestParams | None = None,
        json: JSONValue = None,
        data: Body | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | ClientTimeout | None = None,
        proxy: str | None = None
    ) -> tuple[JSONDict, ClientResponse]:
        url = (
            urljoin(self.base_url + "/", path.lstrip("/"))
            if not path.startswith("http")
            else path
        )
        if _origin(url) != _origin(self.base_url):
            raise FlumeResponseError("Flume request URL is outside the API origin")
        custom = {
            key: value
            for key, value in (headers or {}).items()
            if key.lower() != "authorization"
        }
        if timeout is None:
            timeout = self.timeout
        if not isinstance(timeout, ClientTimeout):
            timeout = ClientTimeout(total=timeout)
        retried = False
        while True:
            await self.auth.ensure_valid()
            sent = self.auth.token
            session = self.auth.session
            async with session.request(
                method.upper(),
                url,
                params=_params(params),
                json=json,
                data=data,
                headers=_headers(session, {**custom, **self.auth.authorization_header}),
                allow_redirects=False,
                raise_for_status=False,
                timeout=timeout,
                proxy=proxy,
            ) as response:
                self.last_response = response
                self.rate_limit.update_from_headers(response.headers)
                result = BufferedResponse(
                    response.status, response.headers, await response.read()
                )
            try:
                envelope = result.json()
            except ValueError as exc:
                if 200 <= response.status < 300 and response.status != 204:
                    raise FlumeResponseError(
                        "Flume returned a non-JSON response"
                    ) from exc
                envelope = {}
            if not isinstance(envelope, dict):
                if 200 <= response.status < 300:
                    raise FlumeResponseError("Flume returned a non-object response")
                envelope = {}
            if response.status == 401 and not retried:
                await self.auth._authorize(force=True, rejected=sent)
                if isinstance(data, AsyncIterable):
                    raise FlumeHTTPError(
                        "Cannot replay the request body", result, envelope
                    )
                retried = True
                continue
            if response.status == 401:
                raise FlumeUnauthorizedError(
                    "Flume rejected refreshed credentials", result, envelope
                )
            if response.status == 429:
                raise FlumeRateLimitError(
                    "Flume API rate limit exceeded", result, envelope
                )
            if not 200 <= response.status < 300:
                raise FlumeHTTPError("Flume API request failed", result, envelope)
            if envelope.get("success") is False:
                raise FlumeHTTPError(
                    "Flume API returned an unsuccessful response", result, envelope
                )
            return envelope, response
