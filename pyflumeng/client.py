"""Complete resource client for documented and portal-discovered Flume routes."""

from collections.abc import Mapping
from typing import (
    Any,
    Iterator,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    Type,
    TypeVar,
    Union,
    cast,
    overload,
)
from urllib.parse import urljoin

from requests import Response, Session

from .auth import PersonalAuth, PortalAuth
from .constants import API_BASE_URL, PORTAL_API_URL
from .errors import (
    FlumeCapabilityError,
    FlumeHTTPError,
    FlumeRateLimitError,
    FlumeResponseError,
)
from .models import (
    AccuracyResult,
    ApiClient,
    Budget,
    Contact,
    CurrentFlow,
    Device,
    DoNotAlertSchedule,
    FlumeModel,
    FlumeResponse,
    Insurer,
    Integration,
    Leak,
    Location,
    LocationAccess,
    LocationProfiles,
    Notification,
    ProService,
    PurchaseOption,
    QueryResult,
    Span,
    SpanType,
    Subscription,
    UsageAlert,
    UsageAlertRule,
    UsageSample,
    User,
)
from .types import JSONDict, JSONValue, RequestParams, ResourceId

ModelT = TypeVar("ModelT", bound=FlumeModel)


def _track_replayable_body(value: Any, positions: List[Tuple[Any, int]]) -> bool:
    if value is None or isinstance(value, (str, bytes, bytearray, int, float, bool)):
        return True
    if hasattr(value, "read"):
        try:
            positions.append((value, value.tell()))
            return True
        except (AttributeError, OSError, ValueError):
            return False
    if isinstance(value, Mapping):
        return all(_track_replayable_body(item, positions) for item in value.values())
    if isinstance(value, (list, tuple)):
        return all(_track_replayable_body(item, positions) for item in value)
    return False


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
        json: Optional[JSONValue] = None,
        data: Any = None,
        **kwargs: Any,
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
        json: Optional[JSONValue] = None,
        data: Any = None,
        **kwargs: Any,
    ) -> Tuple[JSONDict, Response]:
        """Execute the request and preserve its response alongside the envelope."""
        url = (
            path
            if path.startswith("http")
            else urljoin(self.base_url + "/", path.lstrip("/"))
        )
        retried = False
        request_timeout = kwargs.pop("timeout", self.timeout)
        custom_headers = kwargs.pop("headers", {}) or {}
        headers = {
            key: value
            for key, value in custom_headers.items()
            if key.lower() != "authorization"
        }
        positions: List[Tuple[Any, int]] = []
        data_replayable = _track_replayable_body(data, positions)
        files_replayable = _track_replayable_body(kwargs.get("files"), positions)
        replayable = data_replayable and files_replayable
        while True:
            self.auth.ensure_valid()
            with self.auth._refresh_lock:
                sent_token = self.auth.token
                request_headers = {**headers, **(self.auth.authorization_header or {})}
            response = self._http_session.request(
                method.upper(),
                url,
                headers=request_headers,
                params=cast(Any, params),
                json=json,
                data=data,
                timeout=request_timeout,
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
        **kwargs: Any,
    ) -> Union[ModelT, List[ModelT]]: ...

    @overload
    def data(
        self,
        method: str,
        path: str,
        model: None = None,
        **kwargs: Any,
    ) -> JSONValue: ...

    def data(
        self,
        method: str,
        path: str,
        model: Optional[Type[FlumeModel]] = None,
        **kwargs: Any,
    ) -> Any:
        """Return the response data parsed into portal-shaped models."""
        required_capability = kwargs.pop("requires_capability", None)
        if required_capability is not None:
            self._require_capability(required_capability)
        return self.response(method, path, model=model, **kwargs).data

    @overload
    def response(
        self,
        method: str,
        path: str,
        model: Type[ModelT],
        **kwargs: Any,
    ) -> FlumeResponse[ModelT]: ...

    @overload
    def response(
        self,
        method: str,
        path: str,
        model: None = None,
        **kwargs: Any,
    ) -> FlumeResponse[JSONValue]: ...

    def response(
        self,
        method: str,
        path: str,
        model: Optional[Type[FlumeModel]] = None,
        **kwargs: Any,
    ) -> FlumeResponse[Any]:
        """Return a typed Flume response envelope."""
        return FlumeResponse(self.request(method, path, **kwargs), model=model)

    def data_one(
        self,
        method: str,
        path: str,
        model: Type[ModelT],
        **kwargs: Any,
    ) -> Optional[ModelT]:
        """Return the first parsed resource, matching portal ``model()`` calls."""
        value = self.data(method, path, model, **kwargs)
        if isinstance(value, list):
            return value[0] if value else None
        return cast(Optional[ModelT], value)

    @overload
    def list_all(
        self,
        path: str,
        params: Optional[RequestParams],
        model: Type[ModelT],
    ) -> List[ModelT]: ...

    @overload
    def list_all(
        self,
        path: str,
        params: Optional[RequestParams] = None,
    ) -> List[FlumeModel]: ...

    def list_all(
        self,
        path: str,
        params: Optional[RequestParams] = None,
        model: Type[FlumeModel] = FlumeModel,
    ) -> Any:
        """Fetch every page from a paginated Flume list endpoint."""
        results: List[FlumeModel] = []
        for page in self.iter_pages(path, params=params, model=model):
            page_data = page.data or []
            if isinstance(page_data, list):
                results.extend(cast(List[FlumeModel], page_data))
            else:
                results.append(cast(FlumeModel, page_data))
        return results

    @overload
    def iter_pages(
        self,
        path: str,
        params: Optional[RequestParams],
        model: Type[ModelT],
    ) -> Iterator[FlumeResponse[ModelT]]: ...

    @overload
    def iter_pages(
        self,
        path: str,
        params: Optional[RequestParams] = None,
    ) -> Iterator[FlumeResponse[FlumeModel]]: ...

    def iter_pages(
        self,
        path: str,
        params: Optional[RequestParams] = None,
        model: Type[FlumeModel] = FlumeModel,
    ) -> Any:
        """Yield typed response envelopes for each page of a list endpoint.

        A repeated pagination link is treated as a server-side pagination
        failure and stops traversal instead of causing an infinite loop.
        """
        request_params = {
            key: str(value).lower() if isinstance(value, bool) else value
            for key, value in (params or {}).items()
        }
        request_params.setdefault("limit", 2000)
        request_params.setdefault("offset", 0)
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
            page = self.response("GET", next_path, model=model, params=request_params)
            yield page
            next_path = page.next_url
            request_params = {}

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

    def list_devices(self, **params: JSONValue) -> List[Device]:
        return self.list_all(self._user_path("/devices"), params, Device)

    def get_device(
        self, device_id: ResourceId, **params: JSONValue
    ) -> Optional[Device]:
        return self.data_one(
            "GET",
            self._user_path("/devices/{0}".format(device_id)),
            Device,
            params=params,
        )

    def query(self, device_id: ResourceId, payload: JSONDict) -> List[QueryResult]:
        """Execute queries in batches supported by the Flume API."""
        queries = payload.get("queries")
        path = self._user_path("/devices/{0}/query".format(device_id))
        if not isinstance(queries, list) or len(queries) <= 10:
            return cast(
                List[QueryResult], self.data("POST", path, QueryResult, json=payload)
            )
        combined = QueryResult()
        for offset in range(0, len(queries), 10):
            chunk = dict(payload)
            chunk["queries"] = queries[offset : offset + 10]
            for result in cast(
                List[QueryResult], self.data("POST", path, QueryResult, json=chunk)
            ):
                combined.update(result.to_dict())
        return [combined]

    def get_usage_history(
        self,
        device_id: ResourceId,
        since_datetime: str,
        until_datetime: str,
        bucket: str,
        *,
        group_multiplier: int = 1,
        operation: Optional[str] = None,
        units: str = "GALLONS",
        sort_direction: str = "ASC",
        types: Optional[Union[str, Sequence[str]]] = None,
    ) -> List[UsageSample]:
        """Query bucketed water usage and optional appliance breakdowns."""
        query: JSONDict = {
            "request_id": "usage_history",
            "since_datetime": since_datetime,
            "until_datetime": until_datetime,
            "bucket": bucket.upper(),
            "group_multiplier": group_multiplier,
            "units": units.upper(),
            "sort_direction": sort_direction.upper(),
        }
        if operation is not None:
            query["operation"] = operation.upper()
        if types is not None:
            filters = (types,) if isinstance(types, str) else types
            query["types"] = [item.upper() for item in filters]
        samples = [
            UsageSample(sample)
            for result in self.query(device_id, {"queries": [query]})
            for sample in result.get("usage_history", [])
        ]
        return sorted(
            samples,
            key=lambda sample: sample.datetime or "",
            reverse=sort_direction.upper() == "DESC",
        )

    def get_current_flow(self, device_id: ResourceId) -> Optional[CurrentFlow]:
        return self.data_one(
            "GET",
            self._user_path("/devices/{0}/query/active".format(device_id)),
            CurrentFlow,
        )

    # Locations and account mutations.
    def list_locations(self, **params: JSONValue) -> List[Location]:
        return self.list_all(self._user_path("/locations"), params, Location)

    def get_location_profiles(self) -> Optional[LocationProfiles]:
        """Fetch the portal's appliance/profile metadata."""
        return self.data_one("GET", "/location-profiles", LocationProfiles)

    def get_location(self, location_id: ResourceId) -> Optional[Location]:
        return self.data_one(
            "GET", self._user_path("/locations/{0}".format(location_id)), Location
        )

    def create_location(self, payload: JSONDict) -> JSONValue:
        return self.data("POST", self._user_path("/locations"), json=payload)

    def update_location(self, location_id: ResourceId, payload: JSONDict) -> JSONValue:
        return self.data(
            "PATCH", self._user_path("/locations/{0}".format(location_id)), json=payload
        )

    def update_user(self, payload: JSONDict) -> JSONValue:
        return self.data("PATCH", self._user_path(), json=payload)

    def update_password(self, payload: JSONDict) -> JSONValue:
        return self.data("PATCH", self._user_path("/password"), json=payload)

    def update_email(self, payload: JSONDict) -> JSONValue:
        return self.data("PATCH", self._user_path("/email"), json=payload)

    # Notifications, alerts, and rules.
    def list_notifications(self, **params: JSONValue) -> List[Notification]:
        return self.list_all(self._user_path("/notifications"), params, Notification)

    def update_notification(
        self, notification_id: ResourceId, payload: JSONDict
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path("/notifications/{0}".format(notification_id)),
            json=payload,
        )

    def delete_notification(self, notification_id: ResourceId) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "DELETE", self._user_path("/notifications/{0}".format(notification_id))
        )

    def list_usage_alerts(self, **params: JSONValue) -> List[UsageAlert]:
        return self.list_all(self._user_path("/usage-alerts"), params, UsageAlert)

    def list_event_rules(
        self,
        device_id: ResourceId,
        **params: JSONValue,
    ) -> List[UsageAlertRule]:
        return self.list_all(
            self._user_path("/devices/{0}/rules".format(device_id)),
            params,
            UsageAlertRule,
        )

    def list_usage_alert_rules(
        self,
        device_id: ResourceId,
        **params: JSONValue,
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
        self, device_id: ResourceId, payload: JSONDict
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST",
            self._user_path("/devices/{0}/rules/usage-alerts".format(device_id)),
            json=payload,
        )

    def update_usage_alert_rule(
        self,
        device_id: ResourceId,
        rule_id: ResourceId,
        payload: JSONDict,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path(
                "/devices/{0}/rules/usage-alerts/{1}".format(device_id, rule_id)
            ),
            json=payload,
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

    def list_leaks(self, device_id: ResourceId) -> List[Leak]:
        """Return all active leaks for the device."""
        return cast(
            List[Leak],
            self.data(
                "GET",
                self._user_path("/devices/{0}/leaks/active".format(device_id)),
                Leak,
            ),
        )

    def get_leak(self, device_id: ResourceId, leak_id: ResourceId) -> Optional[Leak]:
        return self.data_one(
            "GET",
            self._user_path("/devices/{0}/leaks/{1}".format(device_id, leak_id)),
            Leak,
        )

    # Budgets and subscriptions.
    def list_budgets(self, device_id: ResourceId, **params: JSONValue) -> List[Budget]:
        return self.list_all(
            self._user_path("/devices/{0}/budgets".format(device_id)), params, Budget
        )

    def get_budget(
        self, device_id: ResourceId, budget_id: ResourceId
    ) -> Optional[Budget]:
        return self.data_one(
            "GET",
            self._user_path("/devices/{0}/budgets/{1}".format(device_id, budget_id)),
            Budget,
        )

    def create_budget(self, device_id: ResourceId, payload: JSONDict) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST",
            self._user_path("/devices/{0}/budgets".format(device_id)),
            json=payload,
        )

    def update_budget(
        self,
        device_id: ResourceId,
        budget_id: ResourceId,
        payload: JSONDict,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path("/devices/{0}/budgets/{1}".format(device_id, budget_id)),
            json=payload,
        )

    def delete_budget(self, device_id: ResourceId, budget_id: ResourceId) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "DELETE",
            self._user_path("/devices/{0}/budgets/{1}".format(device_id, budget_id)),
        )

    def list_subscriptions(self, **params: JSONValue) -> List[Subscription]:
        return self.list_all(self._user_path("/subscriptions"), params, Subscription)

    def get_subscription(self, subscription_id: ResourceId) -> Optional[Subscription]:
        return self.data_one(
            "GET",
            self._user_path("/subscriptions/{0}".format(subscription_id)),
            Subscription,
        )

    def create_location_subscription(
        self,
        location_id: ResourceId,
        payload: JSONDict,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST",
            self._user_path("/locations/{0}/subscriptions".format(location_id)),
            json=payload,
        )

    def update_subscription(
        self, subscription_id: ResourceId, payload: JSONDict
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path("/subscriptions/{0}".format(subscription_id)),
            json=payload,
        )

    def delete_subscription(self, subscription_id: ResourceId) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "DELETE", self._user_path("/subscriptions/{0}".format(subscription_id))
        )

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
        **params: JSONValue,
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
        payload: JSONDict,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST",
            self._user_path("/devices/{0}/do-not-alert-schedules".format(device_id)),
            json=payload,
        )

    def update_do_not_alert_schedule(
        self,
        device_id: ResourceId,
        schedule_id: ResourceId,
        payload: JSONDict,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path(
                "/devices/{0}/do-not-alert-schedules/{1}".format(device_id, schedule_id)
            ),
            json=payload,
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

    def update_rule_schedule(
        self,
        device_id: ResourceId,
        rule_id: ResourceId,
        schedule_id: ResourceId,
        payload: JSONDict,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path(
                "/devices/{0}/rules/usage-alerts/{1}/do-not-alert-schedules/{2}".format(
                    device_id, rule_id, schedule_id
                )
            ),
            json=payload,
        )

    def update_rule_shutoff_config(
        self,
        device_id: ResourceId,
        rule_id: ResourceId,
        payload: JSONDict,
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
        **params: JSONValue,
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
        self, location_id: ResourceId, payload: JSONDict
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST",
            self._user_path("/locations/{0}/access".format(location_id)),
            json=payload,
        )

    def revoke_location_access(
        self,
        location_id: ResourceId,
        access_id: ResourceId,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "DELETE",
            self._user_path("/locations/{0}/access/{1}".format(location_id, access_id)),
        )

    def list_integrations(
        self, device_id: ResourceId, **params: JSONValue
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

    def delete_integration(
        self,
        device_id: ResourceId,
        integration_id: Optional[ResourceId] = None,
        *,
        payload: Optional[JSONDict] = None,
    ) -> JSONValue:
        """Unlink an integration using the item or collection route."""
        path = self._user_path("/devices/{0}/integrations".format(device_id))
        if integration_id is not None:
            path += "/{0}".format(integration_id)
        return self.data("DELETE", path, json=payload)

    def list_spans(
        self,
        device_id: ResourceId,
        since_datetime: str,
        until_datetime: str,
        span_types: Sequence[str],
        units: str = "gallons",
    ) -> List[Span]:
        """List portal usage spans for a time range and classification set.

        ``since_datetime`` and ``until_datetime`` use the portal's
        ``YYYY-MM-DD HH:MM:SS`` format.
        """
        if isinstance(span_types, str):
            raise TypeError("span_types must be a sequence of strings, not a string")
        params: RequestParams = {
            "since_datetime": since_datetime,
            "until_datetime": until_datetime,
            "units": units,
            "types": ",".join(span_types),
        }
        return self.list_all(
            self._user_path("/devices/{0}/spans".format(device_id)), params, Span
        )

    def update_span(
        self,
        device_id: ResourceId,
        span_id: ResourceId,
        payload: JSONDict,
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "PATCH",
            self._user_path("/devices/{0}/spans/{1}".format(device_id, span_id)),
            json=payload,
        )

    def list_span_types(
        self, location_id: ResourceId, **params: JSONValue
    ) -> List[SpanType]:
        return self.list_all(
            self._user_path("/locations/{0}/span-types".format(location_id)),
            params,
            SpanType,
        )

    def submit_feedback(self, device_id: ResourceId, payload: JSONDict) -> JSONValue:
        return self.data(
            "POST",
            self._user_path("/devices/{0}/feedback".format(device_id)),
            json=payload,
        )

    def list_meter_accuracy(self, device_id: ResourceId) -> List[AccuracyResult]:
        return cast(
            List[AccuracyResult],
            self.data(
                "GET",
                self._user_path("/devices/{0}/meters/accuracy".format(device_id)),
                AccuracyResult,
            ),
        )

    def submit_meter_accuracy(
        self, device_id: ResourceId, payload: JSONDict
    ) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST",
            self._user_path("/devices/{0}/meters/accuracy".format(device_id)),
            json=payload,
        )

    def initiate_accuracy_conversation(self, payload: JSONDict) -> JSONValue:
        self._require_capability("portal_writes")
        return self.data(
            "POST", self._user_path("/initiate-accuracy-conversation"), json=payload
        )

    def list_purchase_options(
        self,
        device_id: ResourceId,
        **params: JSONValue,
    ) -> List[PurchaseOption]:
        return self.list_all(
            self._user_path("/devices/{0}/purchase-options".format(device_id)),
            params,
            PurchaseOption,
        )

    def list_pro_services(self, **params: JSONValue) -> List[ProService]:
        return self.list_all("/pro-services", params, ProService)

    def list_insurers(self, **params: JSONValue) -> List[Insurer]:
        return self.list_all("/insurers", params, Insurer)

    def list_clients(self, **params: JSONValue) -> List[ApiClient]:
        return self.list_all(self._user_path("/clients"), params, ApiClient)

    def create_client(self, payload: Optional[JSONDict] = None) -> JSONValue:
        return self.data("POST", self._user_path("/clients"), json=payload or {})

    def list_contacts(self, **params: JSONValue) -> List[Contact]:
        return self.list_all("/contacts", params, Contact)

    def raw_response(self, method: str, path: str, **kwargs: Any) -> Response:
        """Call an endpoint and return the underlying Requests response."""
        return self._request(method, path, **kwargs)[1]
