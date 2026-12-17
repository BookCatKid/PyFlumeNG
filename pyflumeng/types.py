"""Shared public typing aliases for PyFlumeNG."""

from collections.abc import Callable, Iterable, MutableMapping, Sequence
from typing import (
    Dict,
    List,
    Mapping,
    Protocol,
    TypedDict,
    Union,
    runtime_checkable,
)

from requests import PreparedRequest, Response
from requests.cookies import RequestsCookieJar

JSONPrimitive = Union[None, bool, int, float, str]
JSONValue = Union[JSONPrimitive, List["JSONValue"], Dict[str, "JSONValue"]]
JSONDict = Dict[str, JSONValue]
JSONList = List[JSONValue]
ResourceId = Union[int, str]
QueryParam = JSONPrimitive | Sequence[str | int | float]
RequestParams = Mapping[str, QueryParam]


class Readable(Protocol):
    def read(self, size: int = -1, /) -> str | bytes: ...


@runtime_checkable
class Seekable(Protocol):
    def seek(self, offset: int, /) -> int | None: ...
    def tell(self) -> int: ...


FileContent = str | bytes | Readable
FileSpec = (
    FileContent
    | tuple[str | None, FileContent]
    | tuple[str | None, FileContent, str]
    | tuple[str | None, FileContent, str, Mapping[str, str]]
)
RequestBody = (
    FileContent | Iterable[bytes] | Mapping[str, object] | list[tuple[str, QueryParam]]
)


class ResponseHook(Protocol):
    def __call__(self, response: Response, /, **kwargs: object) -> Response | None: ...


class TransportOptions(TypedDict, total=False):
    """Optional requests.Session transport settings."""

    headers: Mapping[str, str | bytes] | None
    timeout: float | tuple[float | None, float | None] | None
    cookies: RequestsCookieJar | MutableMapping[str, str] | None
    files: Mapping[str, FileSpec] | Iterable[tuple[str, FileSpec]] | None
    auth: tuple[str, str] | Callable[[PreparedRequest], PreparedRequest] | None
    allow_redirects: bool
    proxies: MutableMapping[str, str] | None
    hooks: Mapping[str, ResponseHook | Iterable[ResponseHook]] | None
    stream: bool | None
    verify: bool | str | None
    cert: str | tuple[str, str] | None


class RequestOptions(TransportOptions, total=False):
    params: RequestParams | None
    json: JSONValue
    data: RequestBody | None


class _RequiredFlumeToken(TypedDict):
    """Fields every successful Flume OAuth token response must contain."""

    access_token: str


class FlumeToken(_RequiredFlumeToken, total=False):
    """OAuth token fields returned by Flume's Personal and Portal flows."""

    refresh_token: str
    token_type: str
    scope: str
    expires_in: int
