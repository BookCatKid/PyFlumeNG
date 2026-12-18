"""Shared public typing aliases for PyFlumeNG."""

from collections.abc import Callable, Iterable, MutableMapping, Sequence
from dataclasses import dataclass
from typing import (
    Dict,
    List,
    Literal,
    Mapping,
    NotRequired,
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
DashboardScale = Literal["hour", "day", "week", "month", "year"]
PreviousPeriod = Literal["PT1H", "P1D", "P1W", "P1M", "P1Y"]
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


@dataclass(frozen=True, slots=True)
class UsageQuery:
    """One sensor window in a named batch of usage queries."""

    device_id: ResourceId
    since_datetime: str
    until_datetime: str | None
    bucket: Bucket
    group_multiplier: int = 1
    operation: Operation | None = None
    units: Units = "GALLONS"
    sort_direction: SortDirection = "ASC"
    types: Sequence[str] | None = None
    previous_period: PreviousPeriod | None = None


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


class LeakHistoryParams(PageParams, total=False):
    type: Literal[
        "LEAK",
        "PINHOLE",
        "BURST_PIPE",
        "TOILET",
        "IRRIGATION",
        "POOL",
        "WATER_HEATER",
        "WATER_LEFT_ON",
        "OTHER",
        "UNKNOWN",
    ]
    active: bool


class LocationParams(PageParams, total=False):
    status_messages: bool
    profile: bool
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
    emergency_contact: bool
    alert_type: str
    notification_types: int
    notification_type: int
    device_id: ResourceId
    device_type: Literal[1, 2]
    location_id: ResourceId


class ContactParams(PageParams, total=False):
    type: str
    category: str


class LocationFeaturesPayload(TypedDict, total=False):
    use_profile_for_disag: bool
    disaggregation: Literal["ENABLED", "DISABLED"]


class LocationPayload(TypedDict, total=False):
    name: str
    primary_location: bool
    address: str
    address_2: str | None
    city: str
    state: str
    postal_code: str
    building_type: str | None
    insurer_id: ResourceId | None
    away_mode: bool
    features: LocationFeaturesPayload
    profile: dict[str, bool | int | str | None]


class UserPayload(TypedDict, total=False):
    id: ResourceId
    first_name: str
    last_name: str


class PasswordPayload(TypedDict):
    id: NotRequired[ResourceId]
    old_password: str
    password: str


class EmailPayload(TypedDict):
    email_address: str
    password: str


class NotificationPayload(TypedDict):
    read: bool


class ShutoffConfigPayload(TypedDict):
    active: bool


class UsageAlertRulePayload(TypedDict, total=False):
    name: str
    active: bool
    duration: int
    notify_every: int
    advanced_low_flow: bool
    flow_rate: float
    shutoff_config: ShutoffConfigPayload


class BudgetPayload(TypedDict, total=False):
    name: str
    type: Literal["DAILY", "WEEKLY", "MONTHLY"]
    value: float
    actual: float
    thresholds: list[float]
    recur_multiplier: int


class AlertInfoPayload(TypedDict):
    type: str
    info: str


class SubscriptionPayload(TypedDict, total=False):
    contact_name: str
    alert_info: AlertInfoPayload
    notification_types: int
    emergency_contact: bool


class RecurrencePayload(TypedDict):
    tzid: str
    dtstart: str
    freq: str
    interval: int
    byweekday: list[str]
    byhour: int
    byminute: int
    bysecond: int


class DoNotAlertSchedulePayload(TypedDict, total=False):
    name: str
    description: str
    start_time: str
    end_time: str
    rrule_obj: RecurrencePayload
    span_types: list[str]


class LocationAccessPayload(TypedDict):
    email_address: str


class SpanPayload(TypedDict):
    type: str


class FeedbackPayload(TypedDict):
    model: str
    data_id: ResourceId | None
    is_positive: bool
    notes: str


class MeterReadingsPayload(TypedDict):
    since_datetime: str
    until_datetime: str
    since_reading: float
    until_reading: float
    units: str


class MeterAccuracyPayload(MeterReadingsPayload):
    since_image: str
    until_image: str


class AccuracyConversationPayload(MeterReadingsPayload):
    message: str
    since_url: str
    until_url: str
    reading_diff: float
    queried_diff: float
    accuracy: float


LeakAnswer = Literal["YES", "NO", "UNSURE", "NOT_APPLICABLE"]
DiscoveryTime = Literal[
    "ONE_HOUR", "ONE_DAY", "ONE_WEEK", "ONE_MONTH", "LONGER", "NOT_APPLICABLE"
]


class FeedbackDetails(TypedDict, total=False):
    category: str
    feedback: str
    needs_plumber: Literal["YES", "NO"]


class ConfirmedLeakFeedback(FeedbackDetails):
    classification: Literal["LEAK"]
    discovery_time: NotRequired[DiscoveryTime]
    is_damaging: NotRequired[LeakAnswer]
    flume_assisted: NotRequired[LeakAnswer]


class UnintentionalUsageFeedback(FeedbackDetails):
    classification: Literal["UNINTENTIONAL"]
    discovery_time: NotRequired[DiscoveryTime]
    is_helpful: NotRequired[bool]


class NonLeakFeedback(FeedbackDetails):
    classification: Literal["NOT_LEAK"]
    is_helpful: NotRequired[bool]


LeakFeedbackPayload = (
    ConfirmedLeakFeedback | UnintentionalUsageFeedback | NonLeakFeedback
)


class ExpectedUsagePayload(TypedDict):
    enabled: bool
    origin: Literal["SETTINGS", "FEEDBACK"]
    duration_backstop: int
    anchor_leak_id: NotRequired[int]
    anchor_category: NotRequired[str]
    anchor_start_datetime: NotRequired[str]
    anchor_gpm: NotRequired[float]


class MeterPayload(TypedDict, total=False):
    id: int
    location_id: int
    image: str
    text: list[str]
    brand: str
    model: str
    size: str
    visibility: Literal["CLEAR", "UNCLEAR"]
    compatibility: Literal["COMPATIBLE", "INCOMPATIBLE", "UNKNOWN"]
    url: str
    message: str


RequestJSON = (
    JSONValue
    | ExpectedUsagePayload
    | LeakFeedbackPayload
    | MeterPayload
    | AccuracyConversationPayload
    | BudgetPayload
    | DoNotAlertSchedulePayload
    | EmailPayload
    | FeedbackPayload
    | LocationAccessPayload
    | LocationPayload
    | MeterAccuracyPayload
    | NotificationPayload
    | PasswordPayload
    | ShutoffConfigPayload
    | SpanPayload
    | SubscriptionPayload
    | UsageAlertRulePayload
    | UserPayload
)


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
    json: RequestJSON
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
