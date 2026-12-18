"""Shared public typing aliases for PyFlumeNG."""

from collections.abc import Callable, Iterable, MutableMapping, Sequence
from typing import (
    Dict,
    List,
    Literal,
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
Bucket = Literal["MIN", "HR", "DAY", "MON", "YR", "min", "hr", "day", "mon", "yr"]
Operation = Literal[
    "SUM", "AVG", "MIN", "MAX", "CNT", "sum", "avg", "min", "max", "cnt"
]
Units = Literal[
    "GALLONS",
    "LITERS",
    "CUBIC_FEET",
    "CUBIC_METERS",
    "gallons",
    "liters",
    "cubic_feet",
    "cubic_meters",
]
SortDirection = Literal["ASC", "DESC", "asc", "desc"]
QueryParam = JSONPrimitive | Sequence[str | int | float]
RequestParams = Mapping[str, QueryParam]


class PageParams(TypedDict, total=False):
    limit: int
    offset: int
    sort_field: str
    sort_direction: SortDirection


class DeviceParams(PageParams, total=False):
    user: bool
    location: bool
    list_shared: bool
    primary_location: bool
    location_id: ResourceId
    type: Literal[1, 2]


class IntegrationParams(PageParams, total=False):
    type: str


class LeakParams(PageParams, total=False):
    read: bool


class LocationParams(PageParams, total=False):
    list_shared: bool


class NotificationParams(PageParams, total=False):
    device_id: ResourceId
    location_id: ResourceId
    type: int
    types: int
    read: bool | None


class AlertParams(PageParams, total=False):
    device_id: ResourceId
    flume_leak: bool


class SubscriptionParams(PageParams, total=False):
    alert_type: str
    notification_types: int
    notification_type: int
    device_id: ResourceId
    device_type: Literal[1, 2]
    location_id: ResourceId


class ContactParams(PageParams, total=False):
    type: str
    category: str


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
    token_type: str | None
    scope: str | None
    expires_in: int | str | None
