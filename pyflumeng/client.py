"""Complete resource client for documented and portal-discovered Flume routes."""

import csv
import json
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from io import StringIO
from math import ceil
from threading import Lock
from typing import (
    Dict,
    Iterator,
    List,
    Literal,
    Optional,
    Sequence,
    Set,
    Tuple,
    Type,
    TypeVar,
    Union,
    Unpack,
    cast,
    overload,
)
from urllib.parse import parse_qsl, urljoin, urlsplit

from requests import Response, Session
from zoneinfo import ZoneInfo

from .auth import PersonalAuth, PortalAuth
from .constants import API_BASE_URL, PORTAL_API_URL, UNITS_PER_GALLON
from .errors import (
    FlumeCapabilityError,
    FlumeHTTPError,
    FlumeRateLimitError,
    FlumeResponseError,
)
from .models import (
    DASHBOARD_INDOOR_TYPES,
    AccuracyResult,
    ApiClient,
    Budget,
    CompatibilityCheck,
    Contact,
    CreatedResource,
    CurrentFlow,
    DataTransferStatus,
    Device,
    DoNotAlertSchedule,
    FlumeModel,
    FlumeResponse,
    Insurer,
    Integration,
    IntegrationAuth,
    IntegrationAuthorization,
    IntegrationDevice,
    IntegrationProduct,
    Leak,
    LeakCategory,
    LeakFinder,
    Location,
    LocationAccess,
    LocationOrder,
    LocationProfiles,
    MeterDefinition,
    MeterInfo,
    Notification,
    NotificationUsageDetail,
    OrientationStatus,
    ProService,
    PublicUrl,
    PurchaseOption,
    QueryResult,
    ReferralSummary,
    Span,
    SpanType,
    Subscription,
    UsageAlert,
    UsageAlertRule,
    UsageBreakdown,
    UsageBreakdownCategory,
    UsageSample,
    UsageSummary,
    User,
)
from .semantics import (
    BudgetPeriod,
    DoNotAlertWeekday,
    NotificationPreference,
    set_notification_preference_bit,
)
from .semantics import (
    build_budget_payload as _build_budget_payload,
)
from .semantics import (
    build_do_not_alert_schedule_payload as _build_do_not_alert_schedule_payload,
)
from .semantics import (
    build_emergency_contact_payload as _build_emergency_contact_payload,
)
from .semantics import (
    build_smart_leak_rule_payload as _build_smart_leak_rule_payload,
)
from .semantics import (
    build_usage_alert_rule_payload as _build_usage_alert_rule_payload,
)
from .types import (
    AccuracyConversationPayload,
    AlertParams,
    Bucket,
    BudgetPayload,
    ContactParams,
    DashboardScale,
    DeviceParams,
    DoNotAlertSchedulePayload,
    EmailPayload,
    ExpectedUsagePayload,
    FeedbackPayload,
    IntegrationParams,
    JSONDict,
    JSONValue,
    LeakFeedbackPayload,
    LeakHistoryParams,
    LeakParams,
    LocationAccessPayload,
    LocationParams,
    LocationPayload,
    MeterAccuracyPayload,
    MeterPayload,
    NotificationParams,
    NotificationPayload,
    Operation,
    PageParams,
    PasswordPayload,
    PreviousPeriod,
    QueryParam,
    RequestBody,
    RequestJSON,
    RequestOptions,
    RequestParams,
    ResourceId,
    Seekable,
    ShutoffConfigPayload,
    SortDirection,
    SpanPayload,
    SubscriptionParams,
    SubscriptionPayload,
    TransportOptions,
    Units,
    UsageAlertRulePayload,
    UsageQuery,
    UserPayload,
)

ModelT = TypeVar("ModelT", bound=FlumeModel)


def _minute_sums(name: str, start: str, end: str, units: Units) -> List[JSONDict]:
    """Fit each SUM within 1,440 points and the maximum multiplier of 100."""
    since = datetime.fromisoformat(start)
    until = datetime.fromisoformat(end)
    queries: List[JSONDict] = []
    while since < until:
        stop = min(until, since + timedelta(days=100))
        multiplier = ceil((stop - since) / timedelta(days=1))
        query: JSONDict = {
            "request_id": f"{name}_{len(queries)}" if queries else name,
            "bucket": "MIN",
            "since_datetime": since.isoformat(" "),
            "until_datetime": stop.isoformat(" "),
            "operation": "SUM",
            "units": units.upper(),
        }
        if multiplier > 1:
            query["group_multiplier"] = multiplier
        queries.append(query)
        since = stop
    return queries


def _sum_results(response: QueryResult, ids: List[str]) -> Optional[float]:
    """Do not report a partial total when a query has missing data."""
    total = 0.0
    for key in ids:
        samples = response.get(key)
        if isinstance(samples, Mapping):
            samples = [samples]
        if (
            not isinstance(samples, list)
            or len(samples) != 1
            or not isinstance(samples[0], dict)
        ):
            return None
        value = samples[0].get("value")
        if not isinstance(value, (int, float)):
            return None
        total += value
    return total


def _origin(url: str) -> Tuple[str, Optional[str], Optional[int]]:
    """Compare API origins using the effective HTTP or HTTPS port."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise FlumeResponseError("Invalid Flume request URL") from exc
    if parts.username is not None:
        raise FlumeResponseError("Unexpected credentials in Flume request URL")
    if port is None:
        port = {"http": 80, "https": 443}.get(parts.scheme)
    return parts.scheme, parts.hostname, port


def _track_replayable_body(
    value: object, positions: List[Tuple[Seekable, int]]
) -> bool:
    if value is None or isinstance(value, (str, bytes, bytearray, int, float, bool)):
        return True
    if hasattr(value, "read"):
        try:
            if not isinstance(value, Seekable):
                return False
            positions.append((value, value.tell()))
            return True
        except (AttributeError, OSError, ValueError):
            return False
    if isinstance(value, Mapping):
        return all(_track_replayable_body(item, positions) for item in value.values())
    if isinstance(value, (list, tuple)):
        return all(_track_replayable_body(item, positions) for item in value)
    return False


DASHBOARD_SCALES: dict[DashboardScale, tuple[Bucket, PreviousPeriod]] = {
    "hour": ("MIN", "PT1H"),
    "day": ("HR", "P1D"),
    "week": ("DAY", "P1W"),
    "month": ("DAY", "P1M"),
    "year": ("MON", "P1Y"),
}

DEFAULT_PORTAL_SPAN_TYPES: Tuple[str, ...] = (
    "OUTDOOR",
    "INDOOR",
    "SHOWER",
    "TOILET",
    "SOFTENER",
    "CLOTHES_WASHER",
    "DISH_WASHER",
    "POOL",
    "REVERSE_OSMOSIS",
)

DEFAULT_PORTAL_SPAN_DISPLAY_NAMES = {
    "OUTDOOR": "Outdoor",
    "INDOOR": "Indoor",
    "SHOWER": "Shower",
    "TOILET": "Toilet",
    "SOFTENER": "Water Softener",
    "CLOTHES_WASHER": "Clothes Washer",
    "DISH_WASHER": "Dishwasher",
    "POOL": "Pool",
    "REVERSE_OSMOSIS": "Reverse Osmosis",
}


class FlumeClient:
    """Call Flume endpoints with a PersonalAuth or PortalAuth object."""

    def __init__(
        self,
        auth: Union[PersonalAuth, PortalAuth],
        http_session: Optional[Session] = None,
        base_url: Optional[str] = None,
        timeout: float = 30,
    ) -> None:
        self.auth: Union[PersonalAuth, PortalAuth] = auth
        self._preference_lock = Lock()
        auth_session = getattr(auth, "_http_session", None)
        self._http_session: Session = http_session or (
            auth_session if isinstance(auth_session, Session) else Session()
        )
        selected_base_url = (
            PORTAL_API_URL if isinstance(auth, PortalAuth) else API_BASE_URL
        )
        self.base_url: str = (base_url or selected_base_url).rstrip("/")
        self.timeout: float = timeout
        self.last_response: Optional[Response] = None
        self.rate_limit = auth.rate_limit

    def request(
        self,
        method: str,
        path: str,
        params: Optional[RequestParams] = None,
        json: RequestJSON = None,
        data: RequestBody | None = None,
        **kwargs: Unpack[TransportOptions],
    ) -> JSONDict:
        """Return the complete Flume response envelope.

        A 401 refreshes authentication, then retries if the body can be resent.
        Other HTTP errors retain their response envelope.
        """
        return self._request(method, path, params, json, data, **kwargs)[0]

    def _request(
        self,
        method: str,
        path: str,
        params: Optional[RequestParams] = None,
        json: RequestJSON = None,
        data: RequestBody | None = None,
        **kwargs: Unpack[TransportOptions],
    ) -> Tuple[JSONDict, Response]:
        """Execute the request and preserve its response alongside the envelope."""
        url = (
            path
            if path.startswith("http")
            else urljoin(self.base_url + "/", path.lstrip("/"))
        )
        if _origin(url) != _origin(self.base_url):
            raise FlumeResponseError("Flume request URL is outside the API origin")
        if params:
            params = {
                key: str(value).lower() if isinstance(value, bool) else value
                for key, value in params.items()
            }
        retried = False
        kwargs.setdefault("timeout", self.timeout)
        custom_headers = kwargs.get("headers") or {}
        headers = {
            key: value
            for key, value in custom_headers.items()
            if key.lower() != "authorization"
        }
        positions: List[Tuple[Seekable, int]] = []
        data_replayable = _track_replayable_body(data, positions)
        files_replayable = _track_replayable_body(kwargs.get("files"), positions)
        replayable = data_replayable and files_replayable
        while True:
            self.auth.ensure_valid()
            with self.auth._refresh_lock:
                sent_token = self.auth.token
                kwargs["headers"] = {
                    **headers,
                    **(self.auth.authorization_header or {}),
                }
            response = self._http_session.request(
                method.upper(),
                url,
                params=params,
                json=json,
                data=data,
                **kwargs,
            )
            self.last_response = response
            if self.rate_limit is not None:
                self.rate_limit.update_from_headers(response.headers)
            try:
                decoded = response.json()
            except ValueError as exc:
                if 200 <= response.status_code < 300 and response.status_code != 204:
                    raise FlumeResponseError(
                        "Flume returned a non-JSON response"
                    ) from exc
                decoded = {}
            if not isinstance(decoded, dict):
                if 200 <= response.status_code < 300:
                    raise FlumeResponseError("Flume returned a non-object response")
                decoded = {}
            envelope = decoded
            if response.status_code == 401 and not retried:
                try:
                    for stream, position in positions:
                        stream.seek(position)
                except (AttributeError, OSError, ValueError):
                    replayable = False
                with self.auth._refresh_lock:
                    if self.auth.token is sent_token:
                        self.auth.refresh()
                if not replayable:
                    raise FlumeHTTPError(
                        "Cannot replay the request body", response, envelope
                    )
                retried = True
                continue
            if response.status_code == 429:
                raise FlumeRateLimitError(
                    "Flume API rate limit exceeded", response, envelope
                )
            if response.status_code < 200 or response.status_code >= 300:
                raise FlumeHTTPError("Flume API request failed", response, envelope)
            if envelope.get("success") is False:
                raise FlumeHTTPError(
                    "Flume API returned an unsuccessful response", response, envelope
                )
            return envelope, response

    @overload
    def data(
        self,
        method: str,
        path: str,
        model: Type[ModelT],
        *,
        requires_capability: str | None = None,
        **kwargs: Unpack[RequestOptions],
    ) -> Union[ModelT, List[ModelT], None]: ...

    @overload
    def data(
        self,
        method: str,
        path: str,
        model: None = None,
        *,
        requires_capability: str | None = None,
        **kwargs: Unpack[RequestOptions],
    ) -> JSONValue: ...

    def data(
        self,
        method: str,
        path: str,
        model: Optional[Type[FlumeModel]] = None,
        *,
        requires_capability: str | None = None,
        **kwargs: Unpack[RequestOptions],
    ) -> FlumeModel | Sequence[FlumeModel] | JSONValue:
        """Return the response data parsed into portal-shaped models."""
        if requires_capability is not None:
            self._require_capability(requires_capability)
        if model is None:
            return self.request(method, path, **kwargs).get("data", [])
        return self.response(method, path, model=model, **kwargs).data

    @overload
    def response(
        self,
        method: str,
        path: str,
        model: Type[ModelT],
        **kwargs: Unpack[RequestOptions],
    ) -> FlumeResponse[ModelT]: ...

    @overload
    def response(
        self,
        method: str,
        path: str,
        model: None = None,
        **kwargs: Unpack[RequestOptions],
    ) -> FlumeResponse[JSONValue]: ...

    def response(
        self,
        method: str,
        path: str,
        model: Optional[Type[ModelT]] = None,
        **kwargs: Unpack[RequestOptions],
    ) -> FlumeResponse[ModelT] | FlumeResponse[JSONValue]:
        """Return a typed Flume response envelope."""
        return FlumeResponse(self.request(method, path, **kwargs), model=model)

    def data_one(
        self,
        method: str,
        path: str,
        model: Type[ModelT],
        **kwargs: Unpack[RequestOptions],
    ) -> Optional[ModelT]:
        """Return the first parsed resource, matching portal ``model()`` calls."""
        value = self.data(method, path, model, **kwargs)
        if isinstance(value, list):
            return value[0] if value else None
        return value

    @overload
    def list_all(self, path: str, *, model: Type[ModelT]) -> List[ModelT]: ...

    @overload
    def list_all(
        self,
        path: str,
        params: RequestParams | PageParams | None,
        model: Type[ModelT],
    ) -> List[ModelT]: ...

    @overload
    def list_all(
        self,
        path: str,
        params: RequestParams | PageParams | None = None,
    ) -> List[FlumeModel]: ...

    def list_all(
        self,
        path: str,
        params: RequestParams | PageParams | None = None,
        model: Type[FlumeModel] = FlumeModel,
    ) -> Sequence[FlumeModel]:
        """Fetch every page from a paginated Flume list endpoint."""
        results: List[FlumeModel] = []
        for page in self.iter_pages(path, params=params, model=model):
            page_data = page.data or []
            if isinstance(page_data, list):
                results.extend(page_data)
            else:
                results.append(page_data)
        return results

    @overload
    def iter_pages(
        self, path: str, *, model: Type[ModelT]
    ) -> Iterator[FlumeResponse[ModelT]]: ...

    @overload
    def iter_pages(
        self,
        path: str,
        params: RequestParams | PageParams | None,
        model: Type[ModelT],
    ) -> Iterator[FlumeResponse[ModelT]]: ...

    @overload
    def iter_pages(
        self,
        path: str,
        params: RequestParams | PageParams | None = None,
    ) -> Iterator[FlumeResponse[FlumeModel]]: ...

    def iter_pages(
        self,
        path: str,
        params: RequestParams | PageParams | None = None,
        model: type[ModelT] | None = None,
    ) -> Iterator[FlumeResponse[ModelT] | FlumeResponse[FlumeModel]]:
        """Yield typed response envelopes for each page of a list endpoint.

        A repeated pagination link is treated as a server-side pagination
        failure and stops traversal instead of causing an infinite loop.
        """
        initial_params = dict(cast(RequestParams, params or {}))
        initial_params.setdefault("limit", 2000)
        initial_params.setdefault("offset", 0)
        request_params = initial_params
        next_path: Optional[str] = path
        seen: Set[Tuple[str, Tuple[Tuple[str, str], ...]]] = set()
        while next_path:
            marker = (
                next_path,
                tuple(
                    sorted((key, repr(value)) for key, value in request_params.items())
                ),
            )
            if marker in seen:
                raise RuntimeError("Flume pagination returned a repeated next link")
            seen.add(marker)
            page = self.response(
                "GET", next_path, model=model or FlumeModel, params=request_params
            )
            yield page
            next_path = page.next_url
            if next_path:
                next_keys = {key for key, _ in parse_qsl(urlsplit(next_path).query)}
                request_params = {
                    key: value
                    for key, value in initial_params.items()
                    if key not in next_keys
                }

    def _user_path(self, suffix: str = "") -> str:
        return "/users/{0}{1}".format(self.auth.user_id, suffix)

    def _require_capability(self, capability: str) -> None:
        """Raise before transport when auth lacks a named capability."""
        if capability not in getattr(self.auth, "capabilities", frozenset()):
            raise FlumeCapabilityError(
                "This operation requires '{0}'. Use PortalAuth instead of "
                "PersonalAuth.".format(capability),
            )

    # Documented user, device, query, and flow routes.
    def get_user(self) -> Optional[User]:
        return self.data_one("GET", self._user_path(), User)

    def list_devices(self, **params: Unpack[DeviceParams]) -> List[Device]:
        params.setdefault("user", True)
        params.setdefault("location", True)
        return self.list_all(self._user_path("/devices"), params, Device)

    def get_device(
        self,
        device_id: ResourceId,
        *,
        user: bool | None = None,
        location: bool | None = None,
        **params: QueryParam,
    ) -> Optional[Device]:
        return self.data_one(
            "GET",
            self._user_path("/devices/{0}".format(device_id)),
            Device,
            params={"user": user, "location": location, **params},
        )

    def query(self, device_id: ResourceId, payload: JSONDict) -> List[QueryResult]:
        """Execute queries in batches supported by the Flume API."""
        queries = payload.get("queries")
        path = self._user_path("/devices/{0}/query".format(device_id))
        if not isinstance(queries, list) or len(queries) <= 10:
            results = self.data("POST", path, QueryResult, json=payload)
            if not isinstance(results, list):
                raise FlumeResponseError("Expected a list of query results")
            return results
        combined = QueryResult()
        for offset in range(0, len(queries), 10):
            chunk = dict(payload)
            chunk["queries"] = queries[offset : offset + 10]
            for result in self.query(device_id, chunk):
                combined.update(result.to_dict())
        return [combined]

    def get_usage_history(
        self,
        device_id: ResourceId,
        since_datetime: str,
        until_datetime: Optional[str],
        bucket: Bucket,
        *,
        group_multiplier: int = 1,
        operation: Optional[Operation] = None,
        units: Units = "GALLONS",
        sort_direction: SortDirection = "ASC",
        types: Optional[Union[str, Sequence[str]]] = None,
        previous_period: PreviousPeriod | None = None,
    ) -> List[UsageSample]:
        """Query bucketed water usage and optional appliance breakdowns."""
        window = UsageQuery(
            device_id,
            since_datetime,
            until_datetime,
            bucket,
            group_multiplier=group_multiplier,
            operation=operation,
            units=units,
            sort_direction=sort_direction,
            types=(types,) if isinstance(types, str) else types,
            previous_period=previous_period,
        )
        return self.query_many({"usage_history": window}).get("usage_history", [])

    def query_many(
        self, queries: Mapping[str, UsageQuery]
    ) -> dict[str, list[UsageSample]]:
        """Group named queries by device and match results by request ID."""
        grouped: dict[str, list[JSONValue]] = {}
        normalize = str.lower if isinstance(self.auth, PortalAuth) else str.upper
        for key, window in queries.items():
            if not key:
                raise ValueError("Each usage query needs a nonempty request ID")
            body: JSONDict = {
                "request_id": key,
                "since_datetime": window.since_datetime,
                "bucket": window.bucket.upper(),
                "group_multiplier": window.group_multiplier,
                "units": window.units.upper(),
                "sort_direction": window.sort_direction.upper(),
            }
            if window.until_datetime is not None:
                body["until_datetime"] = window.until_datetime
            if window.operation:
                body["operation"] = window.operation.upper()
            if window.previous_period:
                body["previous_period"] = window.previous_period
            if window.types is not None:
                filters = (
                    (window.types,) if isinstance(window.types, str) else window.types
                )
                body["types"] = [normalize(item) for item in filters]
            grouped.setdefault(str(window.device_id), []).append(body)

        samples: dict[str, list[UsageSample]] = {}
        for device, batch in grouped.items():
            for result in self.query(device, {"queries": batch}):
                for key, rows in result.items():
                    if key not in queries or str(queries[key].device_id) != device:
                        continue
                    if (
                        queries[key].operation
                        and isinstance(rows, Mapping)
                        and "value" in rows
                    ):
                        rows = [rows]
                    if not isinstance(rows, list):
                        raise FlumeResponseError("Expected a list of usage samples")
                    series = samples.setdefault(key, [])
                    for row in rows:
                        if not isinstance(row, Mapping):
                            raise FlumeResponseError("Expected a usage sample object")
                        series.append(UsageSample(row))
        for key, series in samples.items():
            series.sort(
                key=lambda sample: sample.datetime or "",
                reverse=queries[key].sort_direction.upper() == "DESC",
            )
        return {key: samples[key] for key in queries if key in samples}

    def export_usage(
        self,
        device_id: ResourceId,
        since_datetime: str,
        until_datetime: str,
        scale: DashboardScale,
        *,
        units: Units = "GALLONS",
        format: Literal["csv", "json"] = "csv",
    ) -> str:
        """Export dashboard history as CSV or JSON in device-local time."""
        if format not in ("csv", "json"):
            raise ValueError("Expected csv or json")
        start = datetime.fromisoformat(since_datetime)
        end = datetime.fromisoformat(until_datetime)
        if start.tzinfo is not None or end.tzinfo is not None:
            raise ValueError("Use local timestamps without a UTC offset")
        bucket, _ = DASHBOARD_SCALES[scale]
        # The export dialog rounds both endpoints down to the output bucket.
        start = start.replace(second=0, microsecond=0)
        end = end.replace(second=0, microsecond=0)
        if bucket != "MIN":
            start, end = start.replace(minute=0), end.replace(minute=0)
        if bucket in ("DAY", "MON"):
            start, end = start.replace(hour=0), end.replace(hour=0)
        if bucket == "MON":
            start, end = start.replace(day=1), end.replace(day=1)
        if start >= end:
            raise ValueError("The export needs at least one complete bucket")
        # Scale limits come from the portal export dialog. It reserves two points
        # per window and rejects exports beyond 3,500 times the scale limit.
        limit = {"MIN": 300, "HR": 300, "DAY": 100, "MON": 24}[bucket]
        if bucket == "MON":
            count = (end.year - start.year) * 12 + end.month - start.month
        else:
            step = {
                "MIN": timedelta(minutes=1),
                "HR": timedelta(hours=1),
                "DAY": timedelta(days=1),
            }[bucket]
            count = (end - start) // step
        if count > 3500 * limit:
            raise ValueError("Export range is too large for this scale")
        size = limit - 2
        if bucket == "MON" and isinstance(self.auth, PersonalAuth):
            size = 12  # Personal queries cover at most one year.
        windows: dict[str, UsageQuery] = {}
        while count:
            length = min(size, count)
            if bucket == "MON":
                year, month = divmod(start.month - 1 + length, 12)
                stop = start.replace(year=start.year + year, month=month + 1)
            else:
                stop = start + step * length
            count -= length
            windows[f"export_{len(windows)}"] = UsageQuery(
                device_id,
                start.isoformat(" "),
                stop.isoformat(" "),
                bucket,
                units=units,
            )
            start = stop
        series = self.query_many(windows)
        if series.keys() != windows.keys():
            raise FlumeResponseError("Incomplete export: missing a usage window")
        rows = (sample for key in windows for sample in series[key])
        if format == "json":
            return json.dumps([sample.to_dict() for sample in rows])
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(("datetime", units.lower().replace("_", " ")))
        writer.writerows((sample.datetime, sample.value) for sample in rows)
        return output.getvalue()

    def get_dashboard_usage(
        self,
        device_id: ResourceId,
        since_datetime: str,
        until_datetime: str,
        scale: DashboardScale,
        *,
        units: Units = "GALLONS",
    ) -> list[UsageSample]:
        """Fetch appliance buckets paired with the portal's previous period."""
        bucket, period = DASHBOARD_SCALES[scale]
        return self.get_usage_history(
            device_id,
            since_datetime,
            until_datetime,
            bucket,
            units=units,
            previous_period=period,
            types=(
                "all",
                "outdoor",
                "indoor",
                *DASHBOARD_INDOOR_TYPES,
                "pool",
                "reverse_osmosis",
            ),
        )

    def get_usage_summary(
        self,
        device_id: ResourceId,
        device_tz: Optional[str] = None,
        *,
        scan_interval: timedelta = timedelta(minutes=5),
    ) -> UsageSummary:
        """Read seven water-usage totals in gallons using one device query."""
        if scan_interval <= timedelta(0) or scan_interval % timedelta(minutes=1):
            raise ValueError("scan_interval must be a positive whole number of minutes")
        if device_tz is None:
            device_tz = next(
                (
                    device.location.tz
                    for device in self.list_devices(type=2, list_shared=True)
                    if str(device.id) == str(device_id)
                    and device.location is not None
                    and device.location.tz
                ),
                None,
            )
            if device_tz is None:
                raise ValueError("Device timezone not found; pass device_tz explicitly")

        zone = ZoneInfo(device_tz)
        now_utc = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        now = now_utc.astimezone(zone)
        today = now.replace(hour=0, minute=0)
        # Match PyFlume for longer windows. Flume caps MIN queries at 1,440 points.
        windows = {
            "current_interval": ("MIN", (now_utc - scan_interval).astimezone(zone)),
            "today": ("DAY", today),
            "week_to_date": ("DAY", today - timedelta(days=today.weekday())),
            "month_to_date": ("MON", today.replace(day=1)),
            "last_60_min": ("MIN", (now_utc - timedelta(hours=1)).astimezone(zone)),
            "last_24_hrs": ("HR", (now_utc - timedelta(days=1)).astimezone(zone)),
            "last_30_days": ("DAY", (now_utc - timedelta(days=30)).astimezone(zone)),
        }
        queries: List[JSONValue] = []
        window_ids: Dict[str, List[str]] = {}
        until = now.strftime("%Y-%m-%d %H:%M:%S")
        for name, (bucket, since) in windows.items():
            start = since.strftime("%Y-%m-%d %H:%M:%S")
            # Offset-free local times can reverse or coincide at fall-back.
            # At midnight the new calendar period also has no complete minutes.
            if start >= until:
                continue
            if bucket == "MIN":
                parts = _minute_sums(name, start, until, "GALLONS")
                window_ids[name] = [str(part["request_id"]) for part in parts]
                queries.extend(parts)
                continue
            query: JSONDict = {
                "request_id": name,
                "bucket": bucket,
                "since_datetime": start,
                "until_datetime": until,
                "units": "GALLONS",
            }
            if bucket != "MON":
                query["operation"] = "SUM"
            window_ids[name] = [name]
            queries.append(query)

        results = self.query(device_id, {"queries": queries})
        response = results[0] if results else QueryResult()
        values: JSONDict = {
            name: (
                _sum_results(response, window_ids[name]) if name in window_ids else None
            )
            for name in windows
        }
        return UsageSummary(values)

    def get_current_flow(self, device_id: ResourceId) -> Optional[CurrentFlow]:
        return self.data_one(
            "GET",
            self._user_path("/devices/{0}/query/active".format(device_id)),
            CurrentFlow,
        )

    # Locations and account mutations.
    def list_locations(self, **params: Unpack[LocationParams]) -> List[Location]:
        return self.list_all(self._user_path("/locations"), params, Location)

    def get_location_order(self, location_id: ResourceId) -> LocationOrder | None:
        """Look up the order associated with this installation."""
        return self.data_one(
            "GET", self._user_path(f"/locations/{location_id}/order"), LocationOrder
        )

    def get_referrals(self) -> ReferralSummary | None:
        """Read monthly and lifetime referral counts and sharing links."""
        return self.data_one("GET", self._user_path("/referrals"), ReferralSummary)

    def start_data_transfer(
        self,
        source_location_id: ResourceId,
        destination_location_id: int,
        *,
        delete_old_location: bool = False,
    ) -> DataTransferStatus | None:
        """Transfer history to another location. Keep the source by default."""
        self._require_capability("portal_writes")
        if str(source_location_id) == str(destination_location_id):
            raise ValueError("Source and destination locations must differ")
        return self.data_one(
            "POST",
            self._user_path(f"/locations/{source_location_id}/data-transfer"),
            DataTransferStatus,
            json={
                "dest_location_id": destination_location_id,
                "delete_old_location": delete_old_location,
            },
        )

    def get_data_transfer_status(
        self, location_id: ResourceId, job_id: str
    ) -> DataTransferStatus | None:
        """Read progress for an existing transfer without starting a new one."""
        return self.data_one(
            "GET",
            self._user_path(f"/locations/{location_id}/data-transfer/{job_id}"),
            DataTransferStatus,
        )

    def get_location_profiles(self) -> Optional[LocationProfiles]:
        """Fetch the portal's appliance/profile metadata."""
        return self.data_one("GET", "/location-profiles", LocationProfiles)

    def get_location(self, location_id: ResourceId) -> Optional[Location]:
        return self.data_one(
            "GET", self._user_path("/locations/{0}".format(location_id)), Location
        )

    def create_location(self, payload: LocationPayload) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data("POST", self._user_path("/locations"), json=payload)

    def update_location(
        self, location_id: ResourceId, payload: LocationPayload
    ) -> JSONValue:
        if payload.keys() != {"away_mode"}:
            self._require_capability("portal_writes")
        return self.data(
            "PATCH", self._user_path("/locations/{0}".format(location_id)), json=payload
        )

    def update_user(self, payload: UserPayload) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data("PATCH", self._user_path(), json=payload)

    def update_password(self, payload: PasswordPayload) -> JSONValue:
        return self.data("PATCH", self._user_path("/password"), json=payload)

    def update_email(self, payload: EmailPayload) -> JSONValue:
        return self.data("PATCH", self._user_path("/email"), json=payload)

    # Notifications, alerts, and rules.
    def list_notifications(
        self, **params: Unpack[NotificationParams]
    ) -> List[Notification]:
        """List portal history newest first, or unread Personal notifications by default."""
        if isinstance(self.auth, PortalAuth):
            params.setdefault("sort_field", "created_datetime")
            params.setdefault("sort_direction", "DESC")
        else:
            params.setdefault("read", False)
            params.setdefault("sort_direction", "ASC")
        return self.list_all(self._user_path("/notifications"), params, Notification)

    def get_notification(self, notification_id: ResourceId) -> Optional[Notification]:
        """Return one notification by ID using the collection route.

        The customer portal supports PATCH/DELETE on
        ``/notifications/{id}``, but the corresponding GET route returns 404.
        Filter the paginated collection instead so this helper matches the live
        API rather than relying on a route that only looks symmetrical.
        """
        normalized_id = str(notification_id)
        for page in self.iter_pages(
            self._user_path("/notifications"), model=Notification
        ):
            if page.data is None:
                continue
            notifications = page.data if isinstance(page.data, list) else [page.data]
            for notification in notifications:
                if (
                    notification.id is not None
                    and str(notification.id) == normalized_id
                ):
                    return notification
        return None

    def update_notification(
        self, notification_id: ResourceId, payload: NotificationPayload
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path("/notifications/{0}".format(notification_id)),
            json=payload,
        )

    def delete_all_notifications(self) -> None:
        """Delete the entire notification history for this account."""
        self._require_capability("portal_writes")
        self.request("DELETE", self._user_path("/notifications"))

    def delete_notification(self, notification_id: ResourceId) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "DELETE", self._user_path("/notifications/{0}".format(notification_id))
        )

    def set_notification_read(
        self, notification_id: ResourceId, read: bool = True
    ) -> JSONValue:
        """Set notification read state using the portal's frontend payload."""
        return self.update_notification(notification_id, {"read": bool(read)})

    def build_notification_usage_query(
        self,
        notification: Notification,
        units: Units = "GALLONS",
    ) -> Optional[JSONDict]:
        """Build the portal's AVG re-query for a usage-alert notification."""
        extra = notification.extra
        query = extra.query if extra is not None else None
        if (
            query is None
            or not query.bucket
            or not query.since_datetime
            or not query.until_datetime
        ):
            return None
        return {
            "queries": [
                {
                    "request_id": "notification_detail",
                    "bucket": query.bucket,
                    "since_datetime": query.since_datetime,
                    "until_datetime": query.until_datetime,
                    "operation": "AVG",
                    "units": units.upper(),
                }
            ]
        }

    def get_notification_usage_detail(
        self,
        notification: Union[Notification, ResourceId],
        units: Units = "GALLONS",
    ) -> Optional[NotificationUsageDetail]:
        """Re-query one usage notification and return portal-style AVG detail."""
        item = (
            notification
            if isinstance(notification, Notification)
            else self.get_notification(notification)
        )
        if item is None:
            return None
        payload = self.build_notification_usage_query(item, units)
        if payload is None or item.extra is None or item.extra.query is None:
            return None
        query = item.extra.query
        device_id = item.device_id
        if device_id is None:
            ids = query.device_id
            if not isinstance(ids, list) or len(ids) != 1:
                return None
            device_id = ids[0]
            if (
                not isinstance(device_id, (str, int))
                or isinstance(device_id, bool)
                or device_id == ""
            ):
                return None
        result = self.query(device_id, payload)
        rows = result[0].get("notification_detail") if result else None
        if isinstance(rows, Mapping):
            rows = [rows]
        values = []
        if isinstance(rows, list):
            for row in rows:
                value = row.get("value") if isinstance(row, Mapping) else None
                if isinstance(value, (int, float)):
                    values.append(float(value))
        average = sum(values) / len(values) if values else None
        unit_name = units.upper()
        average_gpm = None
        if average is not None and query.bucket.upper() == "MIN":
            units_per_gallon = UNITS_PER_GALLON.get(unit_name)
            if units_per_gallon is not None:
                average_gpm = average / units_per_gallon
        return NotificationUsageDetail(
            notification_id=item.id,
            device_id=device_id,
            request_id="notification_detail",
            bucket=query.bucket,
            since_datetime=query.since_datetime,
            until_datetime=query.until_datetime,
            tz=query.tz,
            units=unit_name,
            duration_minutes=query.duration_minutes,
            average=average,
            average_gpm=average_gpm,
            samples=values,
        )

    def list_usage_alerts(self, **params: Unpack[AlertParams]) -> List[UsageAlert]:
        params.setdefault("sort_direction", "ASC")
        return self.list_all(self._user_path("/usage-alerts"), params, UsageAlert)

    def list_event_rules(
        self,
        device_id: ResourceId,
        **params: Unpack[PageParams],
    ) -> List[UsageAlertRule]:
        return self.list_all(
            self._user_path("/devices/{0}/rules".format(device_id)),
            params,
            UsageAlertRule,
        )

    def list_usage_alert_rules(
        self,
        device_id: ResourceId,
        **params: Unpack[PageParams],
    ) -> List[UsageAlertRule]:
        return self.list_all(
            self._user_path("/devices/{0}/rules/usage-alerts".format(device_id)),
            params,
            UsageAlertRule,
        )

    def get_usage_alert_rule(
        self,
        device_id: ResourceId,
        rule_id: ResourceId,
    ) -> Optional[UsageAlertRule]:
        return self.data_one(
            "GET",
            self._user_path(
                "/devices/{0}/rules/usage-alerts/{1}".format(device_id, rule_id)
            ),
            UsageAlertRule,
        )

    def create_usage_alert_rule(
        self, device_id: ResourceId, payload: UsageAlertRulePayload
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST",
            self._user_path("/devices/{0}/rules/usage-alerts".format(device_id)),
            json=payload,
        )

    def create_usage_alert_rule_configured(
        self,
        device_id: ResourceId,
        name: str,
        flow_rate: float,
        duration: int,
        *,
        notify_every: Optional[int] = None,
        active: bool = True,
        shutoff_active: Optional[bool] = None,
    ) -> JSONValue:
        """Create a validated custom rule without requiring callers to shape JSON."""
        return self.create_usage_alert_rule(
            device_id,
            _build_usage_alert_rule_payload(
                name,
                flow_rate,
                duration,
                notify_every=notify_every,
                active=active,
                shutoff_active=shutoff_active,
            ),
        )

    def update_usage_alert_rule(
        self,
        device_id: ResourceId,
        rule_id: ResourceId,
        payload: UsageAlertRulePayload,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path(
                "/devices/{0}/rules/usage-alerts/{1}".format(device_id, rule_id)
            ),
            json=payload,
        )

    def update_usage_alert_rule_configured(
        self,
        device_id: ResourceId,
        rule_id: ResourceId,
        name: str,
        flow_rate: float,
        duration: int,
        *,
        notify_every: Optional[int] = None,
        active: bool = True,
        shutoff_active: Optional[bool] = None,
    ) -> JSONValue:
        """Update a validated custom rule using the portal's editable fields."""
        return self.update_usage_alert_rule(
            device_id,
            rule_id,
            _build_usage_alert_rule_payload(
                name,
                flow_rate,
                duration,
                notify_every=notify_every,
                active=active,
                shutoff_active=shutoff_active,
            ),
        )

    def update_smart_leak_rule_configured(
        self,
        device_id: ResourceId,
        rule_id: ResourceId,
        duration: int,
        *,
        notify_every: int = 0,
        active: bool = True,
    ) -> JSONValue:
        """Update Smart Leak without sending fields the portal intentionally omits."""
        return self.update_usage_alert_rule(
            device_id,
            rule_id,
            _build_smart_leak_rule_payload(
                duration,
                notify_every=notify_every,
                active=active,
            ),
        )

    def delete_usage_alert_rule(
        self, device_id: ResourceId, rule_id: ResourceId
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "DELETE",
            self._user_path(
                "/devices/{0}/rules/usage-alerts/{1}".format(device_id, rule_id)
            ),
        )

    def set_usage_alert_rule_active(
        self,
        device_id: ResourceId,
        rule_id: ResourceId,
        active: bool,
    ) -> JSONValue:
        return self.update_usage_alert_rule(
            device_id, rule_id, {"active": bool(active)}
        )

    def list_leaks(
        self, device_id: ResourceId, **params: Unpack[LeakParams]
    ) -> List[Leak]:
        """Return leak-status records, including subsequent pages."""
        params.setdefault("sort_direction", "ASC")
        return self.list_all(
            self._user_path("/devices/{0}/leaks/active".format(device_id)),
            params,
            Leak,
        )

    def list_leak_history(
        self, device_id: ResourceId, **params: Unpack[LeakHistoryParams]
    ) -> list[Leak]:
        """Read all leak events, newest first. Limit sets the page size."""
        params.setdefault("sort_field", "start_datetime")
        params.setdefault("sort_direction", "DESC")
        return self.list_all(
            self._user_path(f"/devices/{device_id}/leaks"), params, Leak
        )

    def get_latest_leak(self, device_id: ResourceId) -> Leak | None:
        """Fetch the dashboard's most recent leak, including ended leaks."""
        return self.data_one(
            "GET",
            self._user_path(f"/devices/{device_id}/leaks"),
            Leak,
            params={"limit": 1, "sort_field": "id", "sort_direction": "DESC"},
        )

    def submit_leak_feedback(
        self, leak: Leak, payload: LeakFeedbackPayload
    ) -> CreatedResource | None:
        """Create feedback or edit the answers attached to a fetched leak."""
        self._require_capability("portal_writes")
        if leak.device_id is None or leak.id is None:
            raise ValueError("Leak feedback requires a device ID and leak event ID")
        path = self._user_path(f"/devices/{leak.device_id}/leaks/{leak.id}/feedback")
        if leak.feedback is None:
            return self.data_one("POST", path, CreatedResource, json=payload)
        self.request("PATCH", path, json=payload)
        return None

    def dismiss_leak_feedback(self, device_id: ResourceId) -> None:
        """Dismiss the device's current feedback prompt."""
        self._require_capability("portal_writes")
        self.request("POST", self._user_path(f"/devices/{device_id}/leaks/dismiss"))

    def update_expected_usage_config(
        self, device_id: ResourceId, rule_id: ResourceId, payload: ExpectedUsagePayload
    ) -> None:
        """Change the expected usage settings on one smart leak rule."""
        self._require_capability("portal_writes")
        self.request(
            "PATCH",
            self._user_path(
                f"/devices/{device_id}/rules/usage-alerts/{rule_id}/expected-usage-config"
            ),
            json=payload,
        )

    def get_leak_finder(self, location_id: ResourceId) -> LeakFinder | None:
        """Read the initial checks and grouped troubleshooting guides."""
        return self.data_one(
            "GET", self._user_path(f"/locations/{location_id}/leak-finder"), LeakFinder
        )

    def list_leak_categories(self, location_id: ResourceId) -> list[LeakCategory]:
        """Read the flat category catalog, including IDs and precheck flags."""
        return self.list_all(
            self._user_path(f"/locations/{location_id}/leak-finder"),
            {"as_list": True},
            LeakCategory,
        )

    def get_leak(
        self, device_id: ResourceId, leak_id: ResourceId = "active"
    ) -> Optional[Leak]:
        """Fetch a leak, defaulting to the device's current leak status."""
        leak = self.data_one(
            "GET",
            self._user_path("/devices/{0}/leaks/{1}".format(device_id, leak_id)),
            Leak,
        )
        if leak is not None and leak.device_id is None:
            leak.device_id = device_id
        return leak

    def get_active_leak(self, device_id: ResourceId) -> Leak | None:
        """Resolve the active status to the event shown on the dashboard."""
        status = self.get_leak(device_id)
        if status is None or not status.active:
            return None
        if status.leak_id is None:
            raise FlumeResponseError("Active leak status is missing leak_id")
        event = self.get_leak(device_id, status.leak_id)
        # The leak may have ended between the status and detail requests.
        return event if event is not None and event.active else None

    def get_notification_leak(self, notification: Notification) -> Leak | None:
        """Open the exact leak linked by a smart alert, including completed events."""
        extra = notification.extra
        if (
            extra is None
            or extra.advanced_low_flow is not True
            or extra.leak_id is None
            or extra.leak_id == ""
            or notification.device_id is None
        ):
            return None
        return self.get_leak(notification.device_id, extra.leak_id)

    def get_leak_usage(
        self, leak: Leak, units: Units = "GALLONS", *, whole: bool = False
    ) -> list[UsageSample]:
        """Load the recent chart or the entire event using Flume’s query window."""
        window = leak.whole_query if whole else leak.recent_usage_query
        if window is None:
            return []
        if (
            leak.device_id is None
            or not window.since_datetime
            or not window.until_datetime
            or not window.bucket
        ):
            raise FlumeResponseError("Incomplete leak usage window")
        return self.get_usage_history(
            leak.device_id,
            window.since_datetime,
            window.until_datetime,
            window.bucket,
            group_multiplier=window.group_multiplier or 1,
            units=units,
            types="all",
        )

    # Budgets and subscriptions.
    def list_budgets(
        self, device_id: ResourceId, **params: Unpack[PageParams]
    ) -> List[Budget]:
        return self.list_all(
            self._user_path("/devices/{0}/budgets".format(device_id)),
            params,
            Budget,
        )

    def get_budget(
        self, device_id: ResourceId, budget_id: ResourceId
    ) -> Optional[Budget]:
        return self.data_one(
            "GET",
            self._user_path("/devices/{0}/budgets/{1}".format(device_id, budget_id)),
            Budget,
        )

    def create_budget(self, device_id: ResourceId, payload: BudgetPayload) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST",
            self._user_path("/devices/{0}/budgets".format(device_id)),
            json=payload,
        )

    def create_budget_configured(
        self,
        device_id: ResourceId,
        name: str,
        budget_type: BudgetPeriod,
        value: float,
        *,
        threshold_percentages: Sequence[float] = (75,),
        recur_multiplier: int = 1,
    ) -> JSONValue:
        """Create a budget from user-facing portal percentage thresholds."""
        return self.create_budget(
            device_id,
            _build_budget_payload(
                name,
                budget_type,
                value,
                threshold_percentages=threshold_percentages,
                recur_multiplier=recur_multiplier,
            ),
        )

    def update_budget(
        self,
        device_id: ResourceId,
        budget_id: ResourceId,
        payload: BudgetPayload,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path("/devices/{0}/budgets/{1}".format(device_id, budget_id)),
            json=payload,
        )

    def update_budget_configured(
        self,
        device_id: ResourceId,
        budget_id: ResourceId,
        name: str,
        budget_type: BudgetPeriod,
        value: float,
        *,
        threshold_percentages: Sequence[float] = (75,),
        recur_multiplier: int = 1,
    ) -> JSONValue:
        """Update a budget from user-facing portal percentage thresholds."""
        return self.update_budget(
            device_id,
            budget_id,
            _build_budget_payload(
                name,
                budget_type,
                value,
                threshold_percentages=threshold_percentages,
                recur_multiplier=recur_multiplier,
            ),
        )

    def delete_budget(self, device_id: ResourceId, budget_id: ResourceId) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "DELETE",
            self._user_path("/devices/{0}/budgets/{1}".format(device_id, budget_id)),
        )

    def list_subscriptions(
        self, **params: Unpack[SubscriptionParams]
    ) -> List[Subscription]:
        return self.list_all(self._user_path("/subscriptions"), params, Subscription)

    def list_location_subscriptions(
        self, location_id: ResourceId, *, emergency_contact: bool = False
    ) -> list[Subscription]:
        """Read either regular subscriptions or emergency contacts for one location."""
        return self.list_all(
            self._user_path(f"/locations/{location_id}/subscriptions"),
            {"emergency_contact": emergency_contact},
            Subscription,
        )

    def list_notification_subscriptions(
        self, **params: Unpack[SubscriptionParams]
    ) -> List[Subscription]:
        """List ordinary (non-emergency) notification subscriptions."""
        if isinstance(self.auth, PortalAuth):
            params["emergency_contact"] = False
        return [
            subscription
            for subscription in self.list_subscriptions(**params)
            if not subscription.emergency_contact
        ]

    def list_emergency_contacts(
        self, **params: Unpack[SubscriptionParams]
    ) -> List[Subscription]:
        """List emergency contacts modeled as location subscriptions."""
        if isinstance(self.auth, PortalAuth):
            params["emergency_contact"] = True
        return [
            subscription
            for subscription in self.list_subscriptions(**params)
            if subscription.emergency_contact
        ]

    def get_subscription(self, subscription_id: ResourceId) -> Optional[Subscription]:
        return self.data_one(
            "GET",
            self._user_path("/subscriptions/{0}".format(subscription_id)),
            Subscription,
        )

    def create_location_subscription(
        self,
        location_id: ResourceId,
        payload: SubscriptionPayload,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST",
            self._user_path("/locations/{0}/subscriptions".format(location_id)),
            json=payload,
        )

    def create_emergency_contact(
        self,
        location_id: ResourceId,
        contact_name: str,
        email_address: str,
    ) -> JSONValue:
        """Create the email subscription shape used for an emergency contact."""
        return self.create_location_subscription(
            location_id,
            _build_emergency_contact_payload(contact_name, email_address),
        )

    def update_subscription(
        self, subscription_id: ResourceId, payload: SubscriptionPayload
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path("/subscriptions/{0}".format(subscription_id)),
            json=payload,
        )

    def set_email_preference(
        self, location_id: ResourceId, preference: NotificationPreference, enabled: bool
    ) -> int:
        """Apply an email preference to a location, preserving unrelated bits."""
        self._require_capability("portal_writes")
        with self._preference_lock:
            emails = [
                item
                for item in self.list_notification_subscriptions(
                    location_id=location_id
                )
                if (item.alert_type or "").lower() == "email"
            ]
            if len(emails) > 1:
                raise FlumeResponseError(
                    "Multiple email subscriptions for this location"
                )
            subscription = emails[0] if emails else None
            current = subscription.notification_types if subscription is not None else 0
            mask = set_notification_preference_bit(current, preference, enabled)
            if mask == current:
                return mask
            if subscription is None:
                user = self.get_user()
                if user is None or not user.email_address:
                    raise FlumeResponseError("Missing account email address")
                mask |= int(NotificationPreference.GENERAL)
                self.create_location_subscription(
                    location_id,
                    {
                        "alert_info": {"type": "email", "info": user.email_address},
                        "notification_types": mask,
                    },
                )
            elif subscription.id is None:
                raise FlumeResponseError("Missing email subscription ID")
            elif mask:
                self.update_subscription(subscription.id, {"notification_types": mask})
            else:
                self.delete_subscription(subscription.id)
            return mask

    def set_subscription_notification_preference(
        self,
        subscription_id: ResourceId,
        preference: NotificationPreference,
        enabled: bool,
    ) -> int:
        """Toggle one known preference without dropping unknown bits such as live bit 64."""
        self._require_capability("portal_writes")
        with self._preference_lock:
            subscription = self.get_subscription(subscription_id)
            if subscription is None:
                raise ValueError("subscription was not found")
            updated_mask = set_notification_preference_bit(
                subscription.notification_types,
                preference,
                enabled,
            )
            self.update_subscription(
                subscription_id, {"notification_types": updated_mask}
            )
            return updated_mask

    def update_emergency_contact(
        self,
        subscription_id: ResourceId,
        contact_name: str,
        email_address: str,
    ) -> JSONValue:
        """Update an emergency-contact subscription with the portal payload."""
        return self.update_subscription(
            subscription_id,
            _build_emergency_contact_payload(contact_name, email_address),
        )

    def delete_subscription(self, subscription_id: ResourceId) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "DELETE", self._user_path("/subscriptions/{0}".format(subscription_id))
        )

    def delete_emergency_contact(self, subscription_id: ResourceId) -> JSONValue:
        """Delete an emergency contact through its subscription resource."""
        return self.delete_subscription(subscription_id)

    def create_stripe_portal(self, return_url: str) -> JSONValue:
        return self.data(
            "POST", self._user_path("/stripe-portal"), json={"return_url": return_url}
        )

    def subscribe(self, return_url: str) -> JSONValue:
        return self.data(
            "POST", self._user_path("/subscribe"), json={"return_url": return_url}
        )

    # Portal-only usage schedules and shutoff configuration.
    def list_do_not_alert_schedules(
        self,
        device_id: ResourceId,
        **params: Unpack[PageParams],
    ) -> List[DoNotAlertSchedule]:
        return self.list_all(
            self._user_path("/devices/{0}/do-not-alert-schedules".format(device_id)),
            params,
            DoNotAlertSchedule,
        )

    def get_do_not_alert_schedule(
        self,
        device_id: ResourceId,
        schedule_id: ResourceId,
    ) -> Optional[DoNotAlertSchedule]:
        """Fetch one Do Not Alert schedule."""
        return self.data_one(
            "GET",
            self._user_path(
                "/devices/{0}/do-not-alert-schedules/{1}".format(device_id, schedule_id)
            ),
            DoNotAlertSchedule,
        )

    def create_do_not_alert_schedule(
        self,
        device_id: ResourceId,
        payload: DoNotAlertSchedulePayload,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST",
            self._user_path("/devices/{0}/do-not-alert-schedules".format(device_id)),
            json=payload,
        )

    def create_do_not_alert_schedule_configured(
        self,
        device_id: ResourceId,
        name: str,
        start_time: str,
        end_time: str,
        weekdays: Sequence[Union[str, DoNotAlertWeekday]],
        *,
        interval: int = 1,
        description: str = "",
        span_types: Optional[Sequence[str]] = None,
    ) -> JSONValue:
        """Create a validated weekly Do Not Alert schedule."""
        return self.create_do_not_alert_schedule(
            device_id,
            _build_do_not_alert_schedule_payload(
                name,
                start_time,
                end_time,
                weekdays,
                interval=interval,
                description=description,
                span_types=span_types,
            ),
        )

    def update_do_not_alert_schedule(
        self,
        device_id: ResourceId,
        schedule_id: ResourceId,
        payload: DoNotAlertSchedulePayload,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path(
                "/devices/{0}/do-not-alert-schedules/{1}".format(device_id, schedule_id)
            ),
            json=payload,
        )

    def update_do_not_alert_schedule_configured(
        self,
        device_id: ResourceId,
        schedule_id: ResourceId,
        name: str,
        start_time: str,
        end_time: str,
        weekdays: Sequence[Union[str, DoNotAlertWeekday]],
        *,
        interval: int = 1,
        description: str = "",
        span_types: Optional[Sequence[str]] = None,
    ) -> JSONValue:
        """Update a validated weekly Do Not Alert schedule."""
        return self.update_do_not_alert_schedule(
            device_id,
            schedule_id,
            _build_do_not_alert_schedule_payload(
                name,
                start_time,
                end_time,
                weekdays,
                interval=interval,
                description=description,
                span_types=span_types,
            ),
        )

    def delete_do_not_alert_schedule(
        self,
        device_id: ResourceId,
        schedule_id: ResourceId,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "DELETE",
            self._user_path(
                "/devices/{0}/do-not-alert-schedules/{1}".format(device_id, schedule_id)
            ),
        )

    def update_rule_schedules(
        self,
        device_id: ResourceId,
        rule_id: ResourceId,
        payload: JSONDict,
    ) -> JSONValue:
        """Send a collection PATCH. The portal uses the schedule-specific toggle."""
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path(
                "/devices/{0}/rules/usage-alerts/{1}/do-not-alert-schedules".format(
                    device_id, rule_id
                )
            ),
            json=payload,
        )

    def toggle_usage_alert_schedule(
        self,
        device_id: ResourceId,
        rule_id: ResourceId,
        schedule_id: ResourceId,
        active: bool,
    ) -> JSONValue:
        """Associate a DNA schedule with a rule and set its active state."""
        self._require_capability("portal_writes")
        path = self._user_path(
            "/devices/{0}/rules/usage-alerts/{1}/do-not-alert-schedules".format(
                device_id,
                rule_id,
            ),
        )
        return self.data(
            "PATCH",
            path + "/{0}".format(schedule_id),
            json={"active": bool(active)},
        )

    def update_rule_shutoff_config(
        self,
        device_id: ResourceId,
        rule_id: ResourceId,
        payload: ShutoffConfigPayload,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path(
                "/devices/{0}/rules/usage-alerts/{1}/shutoff-config".format(
                    device_id, rule_id
                )
            ),
            json=payload,
        )

    # Sharing, integrations, diagnostics, and support endpoints discovered in the portal.
    def list_location_access(
        self,
        location_id: ResourceId,
        **params: Unpack[PageParams],
    ) -> List[LocationAccess]:
        return self.list_all(
            self._user_path("/locations/{0}/access".format(location_id)),
            params,
            LocationAccess,
        )

    def get_location_access(
        self,
        location_id: ResourceId,
        access_id: ResourceId,
    ) -> Optional[LocationAccess]:
        return self.data_one(
            "GET",
            self._user_path("/locations/{0}/access/{1}".format(location_id, access_id)),
            LocationAccess,
        )

    def grant_location_access(
        self, location_id: ResourceId, payload: LocationAccessPayload
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST",
            self._user_path("/locations/{0}/access".format(location_id)),
            json=payload,
        )

    def share_location(self, location_id: ResourceId, email_address: str) -> JSONValue:
        """Grant shared location access using the portal's email payload."""
        if not email_address or "@" not in email_address:
            raise ValueError("email_address must look like an email address")
        return self.grant_location_access(location_id, {"email_address": email_address})

    def revoke_location_access(
        self,
        location_id: ResourceId,
        access_id: ResourceId,
    ) -> JSONValue:
        """Remove the shared user identified by LocationAccess.user_id."""
        self._require_capability("portal_writes")
        return self.data(
            "DELETE",
            self._user_path("/locations/{0}/access/{1}".format(location_id, access_id)),
        )

    def unshare_location(
        self, location_id: ResourceId, access_id: ResourceId
    ) -> JSONValue:
        """Pass the shared user’s user_id as access_id, not the access row id."""
        return self.revoke_location_access(location_id, access_id)

    def list_integration_products(self, name: str) -> list[IntegrationProduct]:
        """Look up integration setup links by product name, such as YoLink Valve."""
        return self.list_all(
            "/integration-products", {"name": name}, IntegrationProduct
        )

    def authenticate_integration(
        self, product_id: int, *, code: str, state: str
    ) -> IntegrationAuthorization | None:
        """Exchange the provider callback for the devices available to link."""
        self._require_capability("portal_writes")
        return self.data_one(
            "POST",
            f"/integration-products/{product_id}/authenticate",
            IntegrationAuthorization,
            json={"code": code, "state": state},
        )

    def establish_integration(
        self,
        device_id: ResourceId,
        product_id: int,
        auth: IntegrationAuth,
        device: IntegrationDevice,
    ) -> CreatedResource | None:
        """Link one selected provider device to a Flume sensor."""
        self._require_capability("portal_writes")
        return self.data_one(
            "POST",
            self._user_path(f"/devices/{device_id}/integrations"),
            CreatedResource,
            json={
                "product_id": product_id,
                "auth": auth.to_dict(),
                "device": device.to_dict(),
            },
        )

    def upload_integration_image(
        self, device_id: ResourceId, integration_id: ResourceId, image: str
    ) -> None:
        """Upload a base64-encoded installation photo for verification."""
        self._require_capability("portal_writes")
        self.request(
            "POST",
            self._user_path(
                f"/devices/{device_id}/integrations/{integration_id}/image"
            ),
            json={"image": image},
        )

    def verify_integration(
        self, device_id: ResourceId, integration_id: ResourceId, *, insurer_id: int
    ) -> None:
        """Submit the installation for verification with the selected insurer."""
        self._require_capability("portal_writes")
        self.request(
            "POST",
            self._user_path(
                f"/devices/{device_id}/integrations/{integration_id}/verify"
            ),
            json={"insurer_id": insurer_id},
        )

    def list_integrations(
        self, device_id: ResourceId, **params: Unpack[IntegrationParams]
    ) -> List[Integration]:
        return self.list_all(
            self._user_path("/devices/{0}/integrations".format(device_id)),
            params,
            Integration,
        )

    def get_integration(
        self,
        device_id: ResourceId,
        integration_id: ResourceId,
    ) -> Optional[Integration]:
        return self.data_one(
            "GET",
            self._user_path(
                "/devices/{0}/integrations/{1}".format(device_id, integration_id)
            ),
            Integration,
        )

    def command_integration(
        self,
        device_id: ResourceId,
        integration_id: ResourceId,
        state: JSONValue,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST",
            self._user_path(
                "/devices/{0}/integrations/{1}/command".format(
                    device_id, integration_id
                )
            ),
            json={"state": state},
        )

    def refresh_integration(
        self,
        device_id: ResourceId,
        integration_id: ResourceId,
    ) -> JSONValue:
        return self.data(
            "POST",
            self._user_path(
                "/devices/{0}/integrations/{1}/refresh".format(
                    device_id, integration_id
                )
            ),
            json={},
        )

    def refresh_valve(
        self, device_id: ResourceId, integration_id: ResourceId
    ) -> Integration | None:
        """Request a status refresh and read back the same valve."""
        self._require_capability("portal_writes")
        self.refresh_integration(device_id, integration_id)
        return self.get_integration(device_id, integration_id)

    def delete_integration(
        self,
        device_id: ResourceId,
        integration_id: Optional[ResourceId] = None,
        *,
        payload: Optional[JSONDict] = None,
    ) -> JSONValue:
        """Unlink by ID or use the legacy collection payload."""
        self._require_capability("portal_writes")
        if isinstance(integration_id, str) and not integration_id.strip():
            raise ValueError("integration_id must not be blank")
        if integration_id is None and not payload:
            raise ValueError("Provide an integration_id or a collection payload")
        path = self._user_path("/devices/{0}/integrations".format(device_id))
        if integration_id is not None:
            path += "/{0}".format(integration_id)
        return self.data("DELETE", path, json=payload)

    def list_shutoff_integrations(self, device_id: ResourceId) -> List[Integration]:
        """List portal shutoff-valve integrations."""
        return self.list_integrations(device_id, type="SHUTOFF_VALVE")

    def list_spans(
        self,
        device_id: ResourceId,
        since_datetime: str,
        until_datetime: str,
        units: Units = "gallons",
        span_types: Optional[Sequence[str]] = None,
    ) -> List[Span]:
        """List portal usage spans for a time range and classification set.

        ``since_datetime`` and ``until_datetime`` use the portal's
        ``YYYY-MM-DD HH:MM:SS`` format. When ``span_types`` is omitted, the
        same classification keys used by the current customer portal are sent.
        """
        if isinstance(span_types, str):
            raise TypeError("span_types must be a sequence of strings, not a string")
        selected_types = DEFAULT_PORTAL_SPAN_TYPES if span_types is None else span_types
        params: RequestParams = {
            "since_datetime": since_datetime,
            "until_datetime": until_datetime,
            "units": units,
            "types": ",".join(selected_types),
        }
        return self.list_all(
            self._user_path("/devices/{0}/spans".format(device_id)), params, Span
        )

    def update_span(
        self,
        device_id: ResourceId,
        span_id: ResourceId,
        payload: SpanPayload,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path("/devices/{0}/spans/{1}".format(device_id, span_id)),
            json=payload,
        )

    def update_span_type(
        self,
        device_id: ResourceId,
        span_id: ResourceId,
        span_type: str | SpanType,
    ) -> JSONValue:
        """Apply a label, respecting the event review permissions on a supplied type."""
        if isinstance(span_type, SpanType):
            if not span_type.can_relabel or not span_type.name:
                raise ValueError("This classification cannot be used for relabeling")
            span_type = span_type.name
        return self.update_span(device_id, span_id, {"type": span_type})

    def list_all_span_types(self) -> list[SpanType]:
        """Read the global catalog, including types unavailable at a location."""
        return self.list_all("/span-types", model=SpanType)

    def list_span_types(
        self, location_id: ResourceId, **params: Unpack[PageParams]
    ) -> List[SpanType]:
        return self.list_all(
            self._user_path("/locations/{0}/span-types".format(location_id)),
            params,
            SpanType,
        )

    def get_usage_breakdown(
        self,
        device_id: ResourceId,
        since_datetime: str,
        until_datetime: str,
        units: Units = "gallons",
        span_types: Optional[Sequence[str]] = None,
        location_id: Optional[ResourceId] = None,
    ) -> UsageBreakdown:
        """Aggregate event classifications separately from the dashboard chart.

        Supplying ``location_id`` also loads span classification metadata so
        Flume's current display names are used. Without it, known portal names
        and a readable fallback are used without an additional API request.
        """
        display_names = dict(DEFAULT_PORTAL_SPAN_DISPLAY_NAMES)
        if isinstance(span_types, str):
            raise TypeError("span_types must be a sequence of strings, not a string")
        requested = (
            None if span_types is None else {name.upper() for name in span_types}
        )
        # Indoor is a residual. Fetch every classification before filtering it.
        include_indoor = requested is None or "INDOOR" in requested
        selected_span_types = (
            ["IRRIGATION", *DEFAULT_PORTAL_SPAN_TYPES] if include_indoor else []
        )
        if location_id is not None:
            classifications = self.list_span_types(location_id)
            for classification in classifications:
                name = classification.name.upper()
                if name not in DEFAULT_PORTAL_SPAN_DISPLAY_NAMES:
                    display_names[name] = (
                        classification.display_name
                        or classification.labeled_as
                        or self._span_display_name(name)
                    )
            if include_indoor:
                selected_span_types = [
                    classification.name.upper()
                    for classification in classifications
                    if classification.name and classification.can_view
                ]
                if "IRRIGATION" not in selected_span_types:
                    selected_span_types.append("IRRIGATION")

        if requested is not None:
            # Both raw classifications contribute to the displayed Outdoor total.
            if requested & {"OUTDOOR", "IRRIGATION"}:
                requested.update({"OUTDOOR", "IRRIGATION"})
            selected_span_types.extend(
                sorted(requested.difference(selected_span_types))
            )

        spans = self.list_spans(
            device_id,
            since_datetime,
            until_datetime,
            units=units,
            span_types=selected_span_types,
        )

        usage_by_type: Dict[str, float] = {}
        counts_by_type: Dict[str, int] = {}
        for span in spans:
            span_type = (span.type or "UNKNOWN").upper()
            usage_by_type[span_type] = usage_by_type.get(span_type, 0.0) + float(
                span.total
            )
            counts_by_type[span_type] = counts_by_type.get(span_type, 0) + 1

        irrigation_usage = usage_by_type.pop("IRRIGATION", 0.0)
        irrigation_count = counts_by_type.pop("IRRIGATION", 0)
        outdoor_usage = usage_by_type.get("OUTDOOR", 0.0) + irrigation_usage
        outdoor_count = counts_by_type.get("OUTDOOR", 0) + irrigation_count
        if outdoor_usage or outdoor_count:
            usage_by_type["OUTDOOR"] = outdoor_usage
            counts_by_type["OUTDOOR"] = outdoor_count

        # Indoor is a portal display bucket, not necessarily a raw span type.
        # The live portal account returned no INDOOR spans for a window where
        # Indoor was displayed. Use whole-house query usage as the authoritative
        # denominator and derive Indoor as the residual after every explicit
        # displayed classification (including Outdoor's irrigation rollup).
        usage_by_type.pop("INDOOR", None)
        counts_by_type.pop("INDOOR", None)
        total_usage = self._get_usage_window_total(
            device_id,
            since_datetime,
            until_datetime,
            units,
        )
        if spans and include_indoor:
            usage_by_type["INDOOR"] = max(
                total_usage - sum(usage_by_type.values()), 0.0
            )
            counts_by_type["INDOOR"] = 0

        categories = [
            UsageBreakdownCategory(
                type=span_type,
                display_name=display_names.get(
                    span_type, self._span_display_name(span_type)
                ),
                usage=usage,
                percentage=(usage / total_usage * 100.0) if total_usage else 0.0,
                span_count=counts_by_type[span_type],
            )
            for span_type, usage in sorted(
                usage_by_type.items(), key=lambda item: (-item[1], item[0])
            )
            if requested is None or span_type in requested
        ]
        return UsageBreakdown(
            since_datetime=since_datetime,
            until_datetime=until_datetime,
            units=units,
            total_usage=total_usage,
            categories=categories,
        )

    def _get_usage_window_total(
        self,
        device_id: ResourceId,
        since_datetime: str,
        until_datetime: str,
        units: Units,
    ) -> float:
        """Return whole-window usage from Flume's device SUM query."""
        parts = _minute_sums(
            "usage_breakdown_total", since_datetime, until_datetime, units
        )
        if not parts:
            raise ValueError("until_datetime must follow since_datetime")
        result = self.query(device_id, {"queries": [*parts]})
        ids = [str(part["request_id"]) for part in parts]
        total = _sum_results(result[0], ids) if result else None
        if total is None:
            raise FlumeResponseError("Incomplete usage breakdown total")
        return total

    @staticmethod
    def _span_display_name(span_type: str) -> str:
        """Turn an unknown API classification key into a readable label."""
        return span_type.replace("_", " ").title()

    def submit_feedback(
        self, device_id: ResourceId, payload: FeedbackPayload
    ) -> JSONValue:
        return self.data(
            "POST",
            self._user_path("/devices/{0}/feedback".format(device_id)),
            json=payload,
        )

    def list_meter_brands(self) -> list[str]:
        """List brands accepted by the meter compatibility checker."""
        brands = self.data("GET", "/meter-brands")
        if not isinstance(brands, list):
            raise FlumeResponseError("Expected a list of meter brands")
        result: list[str] = []
        for brand in brands:
            if not isinstance(brand, str):
                raise FlumeResponseError("Expected a meter brand name")
            result.append(brand)
        return result

    def list_meter_definitions(
        self, brand: str, size: str | None = None
    ) -> list[MeterDefinition]:
        """Look up compatible models, including meters without size information."""
        return self.list_all(
            "/meter-definitions",
            {"brand": brand, "size": size, "check_no_size": True},
            MeterDefinition,
        )

    def check_meter_compatibility(self, payload: MeterPayload) -> MeterInfo | None:
        """Check a meter using a base64 image or recognized text."""
        self._require_capability("portal_writes")
        return self.data_one("POST", "/meters/compatibility", MeterInfo, json=payload)

    def upload_meter_information(
        self, device_id: ResourceId, payload: MeterPayload
    ) -> MeterInfo | None:
        """Save installation details for the meter associated with a sensor."""
        self._require_capability("portal_writes")
        return self.data_one(
            "POST",
            self._user_path(f"/devices/{device_id}/meters"),
            MeterInfo,
            json=payload,
        )

    def start_orientation(self, device_id: ResourceId, *, installing: bool) -> None:
        """Start orientation during installation or troubleshooting."""
        self._require_capability("portal_writes")
        self.request(
            "POST",
            self._user_path(f"/devices/{device_id}/orient"),
            json={"installing": installing},
        )

    def get_orientation_status(self, device_id: ResourceId) -> OrientationStatus | None:
        """Read installation status without initiating sensor orientation."""
        return self.data_one(
            "GET", self._user_path(f"/devices/{device_id}/orient"), OrientationStatus
        )

    def get_compatibility_check(
        self, location_id: ResourceId
    ) -> CompatibilityCheck | None:
        """Check whether Flume recommends running the meter compatibility checker."""
        return self.data_one(
            "GET",
            self._user_path(f"/locations/{location_id}/check-compatibility"),
            CompatibilityCheck,
        )

    def list_meter_accuracy(self, device_id: ResourceId) -> List[AccuracyResult]:
        results = self.data(
            "GET",
            self._user_path("/devices/{0}/meters/accuracy".format(device_id)),
            AccuracyResult,
        )
        if not isinstance(results, list):
            raise FlumeResponseError("Expected a list of accuracy results")
        return results

    def submit_meter_accuracy(
        self, device_id: ResourceId, payload: MeterAccuracyPayload
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST",
            self._user_path("/devices/{0}/meters/accuracy".format(device_id)),
            json=payload,
        )

    def submit_meter_accuracy_readings(
        self,
        device_id: ResourceId,
        since_datetime: str,
        until_datetime: str,
        since_reading: float,
        until_reading: float,
        since_image: str,
        until_image: str,
        units: str,
    ) -> JSONValue:
        """Submit the portal meter-accuracy form payload."""
        return self.submit_meter_accuracy(
            device_id,
            {
                "since_datetime": since_datetime,
                "until_datetime": until_datetime,
                "since_reading": since_reading,
                "until_reading": until_reading,
                "since_image": self._portal_image_data(since_image),
                "until_image": self._portal_image_data(until_image),
                "units": units,
            },
        )

    def initiate_accuracy_conversation(
        self, payload: AccuracyConversationPayload
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST", self._user_path("/initiate-accuracy-conversation"), json=payload
        )

    def start_accuracy_conversation(
        self,
        message: str,
        since_url: str,
        since_datetime: str,
        since_reading: float,
        until_url: str,
        until_datetime: str,
        until_reading: float,
        units: str,
        reading_diff: float,
        queried_diff: float,
        accuracy: float,
    ) -> JSONValue:
        """Start the portal's accuracy-support conversation payload."""
        return self.initiate_accuracy_conversation(
            {
                "message": message,
                "since_url": since_url,
                "since_datetime": since_datetime,
                "since_reading": since_reading,
                "until_url": until_url,
                "until_datetime": until_datetime,
                "until_reading": until_reading,
                "units": units,
                "reading_diff": reading_diff,
                "queried_diff": queried_diff,
                "accuracy": accuracy,
            },
        )

    def list_purchase_options(
        self,
        device_id: ResourceId,
        **params: Unpack[PageParams],
    ) -> List[PurchaseOption]:
        return self.list_all(
            self._user_path("/devices/{0}/purchase-options".format(device_id)),
            params,
            PurchaseOption,
        )

    def list_public_urls(self) -> list[PublicUrl]:
        """Read named links from the Flume mobile catalog."""
        return self.list_all("/urls", model=PublicUrl)

    def list_pro_services(self, **params: Unpack[PageParams]) -> List[ProService]:
        return self.list_all("/pro-services", params, ProService)

    def list_insurers(self, **params: Unpack[PageParams]) -> List[Insurer]:
        return self.list_all("/insurers", params, Insurer)

    def list_clients(self, **params: Unpack[PageParams]) -> List[ApiClient]:
        return self.list_all(self._user_path("/clients"), params, ApiClient)

    def create_client(self, payload: Optional[JSONDict] = None) -> JSONValue:
        return self.data("POST", self._user_path("/clients"), json=payload or {})

    def list_contacts(self, **params: Unpack[ContactParams]) -> List[Contact]:
        return self.list_all("/contacts", params, Contact)

    @staticmethod
    def _portal_image_data(value: str) -> str:
        """Return the Base64 payload sent by the portal's accuracy form."""
        if value.startswith("data:") and "," in value:
            return value.split(",", 1)[1]
        return value

    def raw_response(
        self, method: str, path: str, **kwargs: Unpack[RequestOptions]
    ) -> Response:
        """Call an endpoint and return the underlying Requests response."""
        return self._request(method, path, **kwargs)[1]
