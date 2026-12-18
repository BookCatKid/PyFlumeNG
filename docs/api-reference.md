# API reference

This file is generated from the public signatures and model annotations in the source tree.
Run `python scripts/generate_api_reference.py` after changing public APIs, or use `--check` to verify it is current.

## Public classes

### `PersonalAuth`

Interact with API Authentication.

- `PersonalAuth(username: str, password: str, client_id: str, client_secret: str, flume_token: Optional[Mapping[str, object]] = None, http_session: Optional[Session] = None, timeout: float = DEFAULT_TIMEOUT, on_token_change: Optional[Callable[[FlumeToken], None]] = None) -> None`
  Initialize the data object.
- `token: Optional[FlumeToken]` (property)
      Return authorization token for session.
- `refresh_token() -> None`
  Refresh authorization token for session.
- `refresh() -> None`
  Refresh through the common PyFlumeNG auth interface.
- `ensure_valid() -> None`
  Refresh when the personal token approaches expiry.
- `retrieve_token() -> None`
  Authenticate using the configured Personal API credentials.

### `PortalAuth`

Authenticate using the customer portal OAuth authorization-code flow.

- `PortalAuth(username: str, password: str, flume_token: Optional[Mapping[str, object]] = None, http_session: Optional[Session] = None, timeout: float = DEFAULT_TIMEOUT, on_token_change: Optional[Callable[[FlumeToken], None]] = None) -> None`
  Initialize portal authentication.
- `token: Optional[FlumeToken]` (property)
  Return the current portal token response.
- `retrieve_token() -> None`
  Authenticate through the portal and exchange the authorization code.
- `refresh_token() -> None`
  Refresh the portal token using its form-encoded refresh flow.
- `refresh() -> None`
  Refresh through the common PyFlumeNG auth interface.
- `ensure_valid() -> None`
  Refresh when the portal token approaches expiry.
- `logout() -> JSONDict`
  Revoke any portal refresh token and clear local authentication state.

### `FlumeClient`

Call Flume endpoints with a PersonalAuth or PortalAuth object.

- `FlumeClient(auth: Union[PersonalAuth, PortalAuth], http_session: Optional[Session] = None, base_url: Optional[str] = None, timeout: float = 30) -> None`
- `request(method: str, path: str, params: Optional[RequestParams] = None, json: RequestJSON = None, data: RequestBody | None = None, **kwargs: Unpack[TransportOptions]) -> JSONDict`
  Return the complete Flume response envelope.
- `data(method: str, path: str, model: Type[ModelT], *, requires_capability: str | None = None, **kwargs: Unpack[RequestOptions]) -> Union[ModelT, List[ModelT], None]`
- `data(method: str, path: str, model: None = None, *, requires_capability: str | None = None, **kwargs: Unpack[RequestOptions]) -> JSONValue`
- `response(method: str, path: str, model: Type[ModelT], **kwargs: Unpack[RequestOptions]) -> FlumeResponse[ModelT]`
- `response(method: str, path: str, model: None = None, **kwargs: Unpack[RequestOptions]) -> FlumeResponse[JSONValue]`
- `data_one(method: str, path: str, model: Type[ModelT], **kwargs: Unpack[RequestOptions]) -> Optional[ModelT]`
  Return the first parsed resource, matching portal ``model()`` calls.
- `list_all(path: str, *, model: Type[ModelT]) -> List[ModelT]`
- `list_all(path: str, params: RequestParams | PageParams | None, model: Type[ModelT]) -> List[ModelT]`
- `list_all(path: str, params: RequestParams | PageParams | None = None) -> List[FlumeModel]`
- `iter_pages(path: str, *, model: Type[ModelT]) -> Iterator[FlumeResponse[ModelT]]`
- `iter_pages(path: str, params: RequestParams | PageParams | None, model: Type[ModelT]) -> Iterator[FlumeResponse[ModelT]]`
- `iter_pages(path: str, params: RequestParams | PageParams | None = None) -> Iterator[FlumeResponse[FlumeModel]]`
- `get_user() -> Optional[User]`
- `list_devices(**params: Unpack[DeviceParams]) -> List[Device]`
- `get_device(device_id: ResourceId, *, user: bool | None = None, location: bool | None = None, **params: QueryParam) -> Optional[Device]`
- `query(device_id: ResourceId, payload: JSONDict) -> List[QueryResult]`
  Execute queries in batches supported by the Flume API.
- `get_usage_history(device_id: ResourceId, since_datetime: str, until_datetime: Optional[str], bucket: Bucket, *, group_multiplier: int = 1, operation: Optional[Operation] = None, units: Units = 'GALLONS', sort_direction: SortDirection = 'ASC', types: Optional[Union[str, Sequence[str]]] = None, previous_period: PreviousPeriod | None = None) -> List[UsageSample]`
  Query bucketed water usage and optional appliance breakdowns.
- `query_many(queries: Mapping[str, UsageQuery]) -> dict[str, list[UsageSample]]`
  Group named queries by device and match results by request ID.
- `export_usage(device_id: ResourceId, since_datetime: str, until_datetime: str, scale: DashboardScale, *, units: Units = 'GALLONS', format: Literal['csv', 'json'] = 'csv') -> str`
  Export dashboard history as CSV or JSON in device-local time.
- `get_dashboard_usage(device_id: ResourceId, since_datetime: str, until_datetime: str, scale: DashboardScale, *, units: Units = 'GALLONS') -> list[UsageSample]`
  Fetch appliance buckets paired with the portal's previous period.
- `get_usage_summary(device_id: ResourceId, device_tz: Optional[str] = None, *, scan_interval: timedelta = timedelta(minutes=5)) -> UsageSummary`
  Read seven water-usage totals in gallons using one device query.
- `get_current_flow(device_id: ResourceId) -> Optional[CurrentFlow]`
- `list_locations(**params: Unpack[LocationParams]) -> List[Location]`
- `get_location_order(location_id: ResourceId) -> LocationOrder | None`
  Look up the order associated with this installation.
- `get_referrals() -> ReferralSummary | None`
  Read monthly and lifetime referral counts and sharing links.
- `start_data_transfer(source_location_id: ResourceId, destination_location_id: int, *, delete_old_location: bool = False) -> DataTransferStatus | None`
  Transfer history to another location. Keep the source by default.
- `get_data_transfer_status(location_id: ResourceId, job_id: str) -> DataTransferStatus | None`
  Read progress for an existing transfer without starting a new one.
- `get_location_profiles() -> Optional[LocationProfiles]`
  Fetch the portal's appliance/profile metadata.
- `get_location(location_id: ResourceId) -> Optional[Location]`
- `create_location(payload: LocationPayload) -> JSONValue`
- `update_location(location_id: ResourceId, payload: LocationPayload) -> JSONValue`
- `update_user(payload: UserPayload) -> JSONValue`
- `update_password(payload: PasswordPayload) -> JSONValue`
- `update_email(payload: EmailPayload) -> JSONValue`
- `list_notifications(**params: Unpack[NotificationParams]) -> List[Notification]`
  List portal history newest first, or unread Personal notifications by default.
- `get_notification(notification_id: ResourceId) -> Optional[Notification]`
  Return one notification by ID using the collection route.
- `update_notification(notification_id: ResourceId, payload: NotificationPayload) -> JSONValue`
- `delete_all_notifications() -> None`
  Delete the entire notification history for this account.
- `delete_notification(notification_id: ResourceId) -> JSONValue`
- `set_notification_read(notification_id: ResourceId, read: bool = True) -> JSONValue`
  Set notification read state using the portal's frontend payload.
- `build_notification_usage_query(notification: Notification, units: Units = 'GALLONS') -> Optional[JSONDict]`
  Build the portal's AVG re-query for a usage-alert notification.
- `get_notification_usage_detail(notification: Union[Notification, ResourceId], units: Units = 'GALLONS') -> Optional[NotificationUsageDetail]`
  Re-query one usage notification and return portal-style AVG detail.
- `list_usage_alerts(**params: Unpack[AlertParams]) -> List[UsageAlert]`
- `list_event_rules(device_id: ResourceId, **params: Unpack[PageParams]) -> List[UsageAlertRule]`
- `list_usage_alert_rules(device_id: ResourceId, **params: Unpack[PageParams]) -> List[UsageAlertRule]`
- `get_usage_alert_rule(device_id: ResourceId, rule_id: ResourceId) -> Optional[UsageAlertRule]`
- `create_usage_alert_rule(device_id: ResourceId, payload: UsageAlertRulePayload) -> JSONValue`
- `create_usage_alert_rule_configured(device_id: ResourceId, name: str, flow_rate: float, duration: int, *, notify_every: Optional[int] = None, active: bool = True, shutoff_active: Optional[bool] = None) -> JSONValue`
  Create a validated custom rule without requiring callers to shape JSON.
- `update_usage_alert_rule(device_id: ResourceId, rule_id: ResourceId, payload: UsageAlertRulePayload) -> JSONValue`
- `update_usage_alert_rule_configured(device_id: ResourceId, rule_id: ResourceId, name: str, flow_rate: float, duration: int, *, notify_every: Optional[int] = None, active: bool = True, shutoff_active: Optional[bool] = None) -> JSONValue`
  Update a validated custom rule using the portal's editable fields.
- `update_smart_leak_rule_configured(device_id: ResourceId, rule_id: ResourceId, duration: int, *, notify_every: int = 0, active: bool = True) -> JSONValue`
  Update Smart Leak without sending fields the portal intentionally omits.
- `delete_usage_alert_rule(device_id: ResourceId, rule_id: ResourceId) -> JSONValue`
- `set_usage_alert_rule_active(device_id: ResourceId, rule_id: ResourceId, active: bool) -> JSONValue`
- `list_leaks(device_id: ResourceId, **params: Unpack[LeakParams]) -> List[Leak]`
  Return leak-status records, including subsequent pages.
- `list_leak_history(device_id: ResourceId, **params: Unpack[LeakHistoryParams]) -> list[Leak]`
  Read all leak events, newest first. Limit sets the page size.
- `get_latest_leak(device_id: ResourceId) -> Leak | None`
  Fetch the dashboard's most recent leak, including ended leaks.
- `submit_leak_feedback(leak: Leak, payload: LeakFeedbackPayload) -> CreatedResource | None`
  Create feedback or edit the answers attached to a fetched leak.
- `dismiss_leak_feedback(device_id: ResourceId) -> None`
  Dismiss the device's current feedback prompt.
- `update_expected_usage_config(device_id: ResourceId, rule_id: ResourceId, payload: ExpectedUsagePayload) -> None`
  Change the expected usage settings on one smart leak rule.
- `get_leak_finder(location_id: ResourceId) -> LeakFinder | None`
  Read the initial checks and grouped troubleshooting guides.
- `list_leak_categories(location_id: ResourceId) -> list[LeakCategory]`
  Read the flat category catalog, including IDs and precheck flags.
- `get_leak(device_id: ResourceId, leak_id: ResourceId = 'active') -> Optional[Leak]`
  Fetch a leak, defaulting to the device's current leak status.
- `get_active_leak(device_id: ResourceId) -> Leak | None`
  Resolve the active status to the event shown on the dashboard.
- `get_notification_leak(notification: Notification) -> Leak | None`
  Open the exact leak linked by a smart alert, including completed events.
- `get_leak_usage(leak: Leak, units: Units = 'GALLONS', *, whole: bool = False) -> list[UsageSample]`
  Load the recent chart or the entire event using Flume’s query window.
- `list_budgets(device_id: ResourceId, **params: Unpack[PageParams]) -> List[Budget]`
- `get_budget(device_id: ResourceId, budget_id: ResourceId) -> Optional[Budget]`
- `create_budget(device_id: ResourceId, payload: BudgetPayload) -> JSONValue`
- `create_budget_configured(device_id: ResourceId, name: str, budget_type: BudgetPeriod, value: float, *, threshold_percentages: Sequence[float] = (75,), recur_multiplier: int = 1) -> JSONValue`
  Create a budget from user-facing portal percentage thresholds.
- `update_budget(device_id: ResourceId, budget_id: ResourceId, payload: BudgetPayload) -> JSONValue`
- `update_budget_configured(device_id: ResourceId, budget_id: ResourceId, name: str, budget_type: BudgetPeriod, value: float, *, threshold_percentages: Sequence[float] = (75,), recur_multiplier: int = 1) -> JSONValue`
  Update a budget from user-facing portal percentage thresholds.
- `delete_budget(device_id: ResourceId, budget_id: ResourceId) -> JSONValue`
- `list_subscriptions(**params: Unpack[SubscriptionParams]) -> List[Subscription]`
- `list_location_subscriptions(location_id: ResourceId, *, emergency_contact: bool = False) -> list[Subscription]`
  Read either regular subscriptions or emergency contacts for one location.
- `list_notification_subscriptions(**params: Unpack[SubscriptionParams]) -> List[Subscription]`
  List ordinary (non-emergency) notification subscriptions.
- `list_emergency_contacts(**params: Unpack[SubscriptionParams]) -> List[Subscription]`
  List emergency contacts modeled as location subscriptions.
- `get_subscription(subscription_id: ResourceId) -> Optional[Subscription]`
- `create_location_subscription(location_id: ResourceId, payload: SubscriptionPayload) -> JSONValue`
- `create_emergency_contact(location_id: ResourceId, contact_name: str, email_address: str) -> JSONValue`
  Create the email subscription shape used for an emergency contact.
- `update_subscription(subscription_id: ResourceId, payload: SubscriptionPayload) -> JSONValue`
- `set_email_preference(location_id: ResourceId, preference: NotificationPreference, enabled: bool) -> int`
  Apply an email preference to a location, preserving unrelated bits.
- `set_subscription_notification_preference(subscription_id: ResourceId, preference: NotificationPreference, enabled: bool) -> int`
  Toggle one known preference without dropping unknown bits such as live bit 64.
- `update_emergency_contact(subscription_id: ResourceId, contact_name: str, email_address: str) -> JSONValue`
  Update an emergency-contact subscription with the portal payload.
- `delete_subscription(subscription_id: ResourceId) -> JSONValue`
- `delete_emergency_contact(subscription_id: ResourceId) -> JSONValue`
  Delete an emergency contact through its subscription resource.
- `create_stripe_portal(return_url: str) -> JSONValue`
- `subscribe(return_url: str) -> JSONValue`
- `list_do_not_alert_schedules(device_id: ResourceId, **params: Unpack[PageParams]) -> List[DoNotAlertSchedule]`
- `get_do_not_alert_schedule(device_id: ResourceId, schedule_id: ResourceId) -> Optional[DoNotAlertSchedule]`
  Fetch one Do Not Alert schedule.
- `create_do_not_alert_schedule(device_id: ResourceId, payload: DoNotAlertSchedulePayload) -> JSONValue`
- `create_do_not_alert_schedule_configured(device_id: ResourceId, name: str, start_time: str, end_time: str, weekdays: Sequence[Union[str, DoNotAlertWeekday]], *, interval: int = 1, description: str = '', span_types: Optional[Sequence[str]] = None) -> JSONValue`
  Create a validated weekly Do Not Alert schedule.
- `update_do_not_alert_schedule(device_id: ResourceId, schedule_id: ResourceId, payload: DoNotAlertSchedulePayload) -> JSONValue`
- `update_do_not_alert_schedule_configured(device_id: ResourceId, schedule_id: ResourceId, name: str, start_time: str, end_time: str, weekdays: Sequence[Union[str, DoNotAlertWeekday]], *, interval: int = 1, description: str = '', span_types: Optional[Sequence[str]] = None) -> JSONValue`
  Update a validated weekly Do Not Alert schedule.
- `delete_do_not_alert_schedule(device_id: ResourceId, schedule_id: ResourceId) -> JSONValue`
- `update_rule_schedules(device_id: ResourceId, rule_id: ResourceId, payload: JSONDict) -> JSONValue`
  Send a collection PATCH. The portal uses the schedule-specific toggle.
- `toggle_usage_alert_schedule(device_id: ResourceId, rule_id: ResourceId, schedule_id: ResourceId, active: bool) -> JSONValue`
  Associate a DNA schedule with a rule and set its active state.
- `update_rule_shutoff_config(device_id: ResourceId, rule_id: ResourceId, payload: ShutoffConfigPayload) -> JSONValue`
- `list_location_access(location_id: ResourceId, **params: Unpack[PageParams]) -> List[LocationAccess]`
- `get_location_access(location_id: ResourceId, access_id: ResourceId) -> Optional[LocationAccess]`
- `grant_location_access(location_id: ResourceId, payload: LocationAccessPayload) -> JSONValue`
- `share_location(location_id: ResourceId, email_address: str) -> JSONValue`
  Grant shared location access using the portal's email payload.
- `revoke_location_access(location_id: ResourceId, access_id: ResourceId) -> JSONValue`
  Remove the shared user identified by LocationAccess.user_id.
- `unshare_location(location_id: ResourceId, access_id: ResourceId) -> JSONValue`
  Pass the shared user’s user_id as access_id, not the access row id.
- `list_integration_products(name: str) -> list[IntegrationProduct]`
  Look up integration setup links by product name, such as YoLink Valve.
- `authenticate_integration(product_id: int, *, code: str, state: str) -> IntegrationAuthorization | None`
  Exchange the provider callback for the devices available to link.
- `establish_integration(device_id: ResourceId, product_id: int, auth: IntegrationAuth, device: IntegrationDevice) -> CreatedResource | None`
  Link one selected provider device to a Flume sensor.
- `upload_integration_image(device_id: ResourceId, integration_id: ResourceId, image: str) -> None`
  Upload a base64-encoded installation photo for verification.
- `verify_integration(device_id: ResourceId, integration_id: ResourceId, *, insurer_id: int) -> None`
  Submit the installation for verification with the selected insurer.
- `list_integrations(device_id: ResourceId, **params: Unpack[IntegrationParams]) -> List[Integration]`
- `get_integration(device_id: ResourceId, integration_id: ResourceId) -> Optional[Integration]`
- `command_integration(device_id: ResourceId, integration_id: ResourceId, state: JSONValue) -> JSONValue`
- `refresh_integration(device_id: ResourceId, integration_id: ResourceId) -> JSONValue`
- `refresh_valve(device_id: ResourceId, integration_id: ResourceId) -> Integration | None`
  Request a status refresh and read back the same valve.
- `delete_integration(device_id: ResourceId, integration_id: Optional[ResourceId] = None, *, payload: Optional[JSONDict] = None) -> JSONValue`
  Unlink by ID or use the legacy collection payload.
- `list_shutoff_integrations(device_id: ResourceId) -> List[Integration]`
  List portal shutoff-valve integrations.
- `list_spans(device_id: ResourceId, since_datetime: str, until_datetime: str, units: Units = 'gallons', span_types: Optional[Sequence[str]] = None) -> List[Span]`
  List portal usage spans for a time range and classification set.
- `update_span(device_id: ResourceId, span_id: ResourceId, payload: SpanPayload) -> JSONValue`
- `update_span_type(device_id: ResourceId, span_id: ResourceId, span_type: str | SpanType) -> JSONValue`
  Apply a label, respecting the event review permissions on a supplied type.
- `list_all_span_types() -> list[SpanType]`
  Read the global catalog, including types unavailable at a location.
- `list_span_types(location_id: ResourceId, **params: Unpack[PageParams]) -> List[SpanType]`
- `get_usage_breakdown(device_id: ResourceId, since_datetime: str, until_datetime: str, units: Units = 'gallons', span_types: Optional[Sequence[str]] = None, location_id: Optional[ResourceId] = None) -> UsageBreakdown`
  Aggregate event classifications separately from the dashboard chart.
- `submit_feedback(device_id: ResourceId, payload: FeedbackPayload) -> JSONValue`
- `list_meter_brands() -> list[str]`
  List brands accepted by the meter compatibility checker.
- `list_meter_definitions(brand: str, size: str | None = None) -> list[MeterDefinition]`
  Look up compatible models, including meters without size information.
- `check_meter_compatibility(payload: MeterPayload) -> MeterInfo | None`
  Check a meter using a base64 image or recognized text.
- `upload_meter_information(device_id: ResourceId, payload: MeterPayload) -> MeterInfo | None`
  Save installation details for the meter associated with a sensor.
- `start_orientation(device_id: ResourceId, *, installing: bool) -> None`
  Start orientation during installation or troubleshooting.
- `get_orientation_status(device_id: ResourceId) -> OrientationStatus | None`
  Read installation status without initiating sensor orientation.
- `get_compatibility_check(location_id: ResourceId) -> CompatibilityCheck | None`
  Check whether Flume recommends running the meter compatibility checker.
- `list_meter_accuracy(device_id: ResourceId) -> List[AccuracyResult]`
- `submit_meter_accuracy(device_id: ResourceId, payload: MeterAccuracyPayload) -> JSONValue`
- `submit_meter_accuracy_readings(device_id: ResourceId, since_datetime: str, until_datetime: str, since_reading: float, until_reading: float, since_image: str, until_image: str, units: str) -> JSONValue`
  Submit the portal meter-accuracy form payload.
- `initiate_accuracy_conversation(payload: AccuracyConversationPayload) -> JSONValue`
- `start_accuracy_conversation(message: str, since_url: str, since_datetime: str, since_reading: float, until_url: str, until_datetime: str, until_reading: float, units: str, reading_diff: float, queried_diff: float, accuracy: float) -> JSONValue`
  Start the portal's accuracy-support conversation payload.
- `list_purchase_options(device_id: ResourceId, **params: Unpack[PageParams]) -> List[PurchaseOption]`
- `list_public_urls() -> list[PublicUrl]`
  Read named links from the Flume mobile catalog.
- `list_pro_services(**params: Unpack[PageParams]) -> List[ProService]`
- `list_insurers(**params: Unpack[PageParams]) -> List[Insurer]`
- `list_clients(**params: Unpack[PageParams]) -> List[ApiClient]`
- `create_client(payload: Optional[JSONDict] = None) -> JSONValue`
- `list_contacts(**params: Unpack[ContactParams]) -> List[Contact]`
- `raw_response(method: str, path: str, **kwargs: Unpack[RequestOptions]) -> Response`
  Call an endpoint and return the underlying Requests response.

### `RateLimitState`

Track a baseline and the latest server-advertised quota.

- `RateLimitState(baseline: int) -> None`
- `reset_at: Optional[datetime]` (property)
  Return reset time as a UTC datetime, if available.
- `update_from_headers(headers: Mapping[str, str]) -> None`
  Update values from standard Flume rate-limit headers.
- `to_dict() -> Dict[str, Optional[Union[int, str]]]`
  Return serializable rate-limit state.

## Portal semantic helpers

### `NotificationPreference`

Known notification-subscription bits used by the current portal.

| Name | Value |
| --- | --- |
| `USAGE_ALERT` | `1` |
| `BUDGET` | `2` |
| `GENERAL` | `4` |
| `HEARTBEAT` | `8` |
| `BATTERY` | `16` |
| `DEVICE_MOVED` | `32` |

### `DoNotAlertWeekday`

Weekday keys used by the portal's weekly Do Not Alert form.

| Name | Value |
| --- | --- |
| `SUNDAY` | `'SU'` |
| `MONDAY` | `'MO'` |
| `TUESDAY` | `'TU'` |
| `WEDNESDAY` | `'WE'` |
| `THURSDAY` | `'TH'` |
| `FRIDAY` | `'FR'` |
| `SATURDAY` | `'SA'` |

### `BudgetPeriod`

Budget recurrence types exposed by the customer portal.

| Name | Value |
| --- | --- |
| `DAILY` | `'DAILY'` |
| `WEEKLY` | `'WEEKLY'` |
| `MONTHLY` | `'MONTHLY'` |

### Payload and bitmask helpers

- `unknown_notification_preference_bits(mask: int) -> int`
  Return subscription bits not named by the current portal bundle.
- `set_notification_preference_bit(mask: int, preference: NotificationPreference, enabled: bool) -> int`
  Toggle one known preference while preserving every unrelated/unknown bit.
- `build_usage_alert_rule_payload(name: str, flow_rate: float, duration: int, *, notify_every: Optional[int] = None, active: bool = True, shutoff_active: Optional[bool] = None, advanced_low_flow: bool = False) -> UsageAlertRulePayload`
  Build a portal-valid usage-alert rule payload.
- `build_smart_leak_rule_payload(duration: int, *, notify_every: int = 0, active: bool = True) -> UsageAlertRulePayload`
  Build only the fields the portal edits on its built-in Smart Leak rule.
- `build_do_not_alert_schedule_payload(name: str, start_time: str, end_time: str, weekdays: Sequence[DoNotAlertWeekday | str], *, interval: int = 1, description: str = '', span_types: Optional[Sequence[str]] = None) -> DoNotAlertSchedulePayload`
  Build the weekly schedule object submitted by the portal form.
- `build_budget_payload(name: str, budget_type: BudgetPeriod, value: float, *, threshold_percentages: Sequence[float] = (75,), recur_multiplier: int = 1) -> BudgetPayload`
  Build a budget payload using the portal's percentage-to-usage conversion.
- `build_emergency_contact_payload(contact_name: str, email_address: str) -> SubscriptionPayload`
  Build the exact subscription payload used for portal emergency contacts.

## Resource models

All resource models inherit `FlumeModel`. API fields are preserved as mapping keys (`model['field']`) and by `to_dict()`. Attribute access (`model.field`) also works unless the name conflicts with a model method or property. For example, `budget.target` is a computed property, while `budget['target']` accesses the original API field, if present.

Assigning a writable property as an attribute invokes its setter (for example, `rule.duration_hour_min = {'hour': 2, 'min': 5}` updates `rule.duration`). Mapping assignment to a colliding key only changes the stored API field.

### `FlumeResponse`

Flume response envelope with typed data and preserved metadata.

| Field | Type |
| --- | --- |
| `success` | `bool` |
| `code` | `Optional[int]` |
| `message` | `Optional[str]` |
| `status_code` | `Optional[int]` |
| `status_message` | `Optional[str]` |
| `http_code` | `Optional[int]` |
| `http_message` | `Optional[str]` |
| `detailed` | `JSONValue` |
| `data` | `Union[ResponseT, List[ResponseT], None]` |
| `count` | `int` |
| `pagination` | `Optional[JSONDict]` |
| `next_url` | `Optional[str]` |
| `previous_url` | `Optional[str]` |

### `User`

Portal user resource.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `email_address` | `str` |
| `first_name` | `str` |
| `last_name` | `str` |
| `type` | `Optional[str]` |
| `phone` | `Optional[str]` |
| `status` | `Optional[str]` |
| `signup_datetime` | `Optional[str]` |
| `invalidate_datetime` | `Optional[str]` |
| `plan` | `Optional['UserPlan']` |
| `referral_link` | `Optional[str]` |
| `name` | `str` |

### `UserPlan`

Subscription/entitlement details returned with portal user reads.

| Field | Type |
| --- | --- |
| `entitlement` | `str` |
| `expire_datetime` | `Optional[str]` |
| `frequency` | `Optional[str]` |
| `one_time_purchase` | `bool` |
| `origin` | `str` |
| `prev_origin` | `Optional[str]` |
| `price` | `Optional[Union[int, float, str]]` |
| `renews` | `bool` |
| `subscribed` | `bool` |
| `trial` | `bool` |

### `Coordinates`

Latitude/longitude pair returned on portal location reads.

| Field | Type |
| --- | --- |
| `latitude` | `float` |
| `longitude` | `float` |

### `LocationFeatures`

Feature flags returned for a portal location.

| Field | Type |
| --- | --- |
| `compatible_meter` | `bool` |
| `disaggregation` | `str` |
| `free_batteries` | `str` |
| `monthly_emails` | `bool` |
| `use_profile_for_disag` | `bool` |

### `ProfileAppliance`

One appliance setting in a grouped household profile.

| Field | Type |
| --- | --- |
| `field` | `str` |
| `display` | `str` |
| `value` | `bool` |

### `LocationProfile`

Household fixture/profile values returned with portal locations.

| Field | Type |
| --- | --- |
| `indoor` | `list[ProfileAppliance]` |
| `outdoor` | `list[ProfileAppliance]` |
| `residents` | `int` |
| `bathrooms` | `int` |
| `auto_fill_pool` | `bool` |
| `bathtub` | `bool` |
| `clothes_washer` | `bool` |
| `dish_washer` | `bool` |
| `drip_irrigation` | `bool` |
| `evaporative_cooler` | `bool` |
| `faucet` | `bool` |
| `hose_irrigation` | `bool` |
| `humidifier` | `bool` |
| `ice_maker` | `bool` |
| `manual_fill_pool` | `bool` |
| `non_wifi_irrigation_controller` | `bool` |
| `ro_system` | `bool` |
| `shower` | `bool` |
| `soaker_hose` | `bool` |
| `sprinklers` | `bool` |
| `toilet` | `bool` |
| `water_softener` | `bool` |
| `wifi_irrigation_controller` | `bool` |

### `LocationOrder`

Order details, when Flume can match an installation to an order.

| Field | Type |
| --- | --- |
| `order_found` | `bool` |
| `order_email_address` | `str \| None` |
| `order_number` | `int \| None` |
| `order_refund_amount` | `float \| None` |
| `order_shipping_address` | `str \| None` |

### `ReferralSummary`

Referral totals and links for the signed-in user.

| Field | Type |
| --- | --- |
| `referral_count` | `int` |
| `monthly_referral_count` | `int` |
| `share_url` | `str \| None` |
| `growsurf_url` | `str \| None` |
| `help_article` | `str \| None` |

### `DataTransferStatus`

Progress of an existing location data transfer.

| Field | Type |
| --- | --- |
| `id` | `str \| None` |
| `status` | `str \| None` |
| `time_remaining` | `float \| None` |
| `time_remaining_string` | `str \| None` |

### `DeviceProblem`

Location status message for the dashboard.

| Field | Type |
| --- | --- |
| `problem` | `str \| None` |
| `severity` | `str \| None` |
| `message` | `str \| None` |
| `link` | `str \| None` |

### `Location`

Flume location/home resource.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `user_id` | `Optional[ResourceId]` |
| `name` | `str` |
| `primary_location` | `bool` |
| `address` | `Optional[str]` |
| `address_2` | `Optional[str]` |
| `city` | `Optional[str]` |
| `state` | `Optional[str]` |
| `postal_code` | `Optional[str]` |
| `country` | `Optional[str]` |
| `tz` | `Optional[str]` |
| `installation` | `JSONValue` |
| `insurer_id` | `Optional[ResourceId]` |
| `building_type` | `Optional[str]` |
| `away_mode` | `bool` |
| `usage_profile` | `JSONValue` |
| `coords` | `Optional[Coordinates]` |
| `geo` | `Optional[Coordinates]` |
| `features` | `Optional[LocationFeatures]` |
| `has_irrigation` | `bool` |
| `has_pool` | `bool` |
| `profile` | `Optional[LocationProfile]` |
| `status_messages` | `list[DeviceProblem]` |
| `dashboard_appliances` | `list[str]` |

### `Device`

Flume bridge or water-sensor device.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `type` | `Optional[int]` |
| `location_id` | `Optional[ResourceId]` |
| `user_id` | `Optional[ResourceId]` |
| `bridge_id` | `Optional[ResourceId]` |
| `name` | `Optional[str]` |
| `description` | `Optional[str]` |
| `registered` | `Optional[bool]` |
| `added_datetime` | `Optional[str]` |
| `oriented` | `bool` |
| `last_seen` | `str` |
| `connected` | `bool` |
| `battery_level` | `Optional[str]` |
| `product` | `Optional[str]` |
| `supports_ap` | `bool` |
| `supports_bluetooth` | `bool` |
| `user` | `Optional[User]` |
| `location` | `Optional[Location]` |

### `Notification`

Portal notification resource.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `device_id` | `Optional[ResourceId]` |
| `user_id` | `Optional[ResourceId]` |
| `type` | `Optional[int]` |
| `message` | `str` |
| `created_datetime` | `Optional[str]` |
| `title` | `str` |
| `read` | `bool` |
| `extra` | `Optional['NotificationExtra']` |
| `event_rule` | `JSONValue` |
| `event_rule_id` | `Optional[int]` |
| `event_triggered` | `bool` |

### `NotificationQuery`

Query metadata embedded in notification ``extra`` payloads.

| Field | Type |
| --- | --- |
| `device_id` | `List[ResourceId]` |
| `bucket` | `str` |
| `request_id` | `str` |
| `since_datetime` | `str` |
| `tz` | `str` |
| `until_datetime` | `str` |
| `operation` | `Optional[str]` |
| `units` | `Optional[str]` |
| `duration_seconds` | `Optional[float]` |
| `duration_minutes` | `Optional[float]` |

### `NotificationExtra`

Known fields in the portal notification ``extra`` object.

| Field | Type |
| --- | --- |
| `advanced_low_flow` | `bool` |
| `leak_id` | `ResourceId \| None` |
| `budget_start` | `Optional[str]` |
| `budget_type` | `Optional[str]` |
| `event_rule_name` | `Optional[str]` |
| `percentage` | `Optional[int]` |
| `query` | `Optional[NotificationQuery]` |

### `UsageAlertQuery`

Query window stored on a triggered usage-alert history item.

| Field | Type |
| --- | --- |
| `device_id` | `List[ResourceId]` |
| `request_id` | `str` |
| `bucket` | `str` |
| `since_datetime` | `str` |
| `until_datetime` | `str` |
| `tz` | `str` |
| `duration_minutes` | `Optional[float]` |

### `UsageAlert`

Triggered usage-alert event.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `device_id` | `Optional[ResourceId]` |
| `triggered_datetime` | `Optional[str]` |
| `flume_leak` | `bool` |
| `query` | `Optional[UsageAlertQuery]` |
| `event_rule_name` | `Optional[str]` |

### `NotificationUsageDetail`

Portal-style AVG re-query details for a usage-alert notification.

| Field | Type |
| --- | --- |
| `notification_id` | `Optional[ResourceId]` |
| `device_id` | `Optional[ResourceId]` |
| `request_id` | `str` |
| `bucket` | `str` |
| `since_datetime` | `str` |
| `until_datetime` | `str` |
| `tz` | `str` |
| `units` | `str` |
| `duration_minutes` | `Optional[float]` |
| `average` | `Optional[float]` |
| `average_gpm` | `Optional[float]` |
| `samples` | `List[float]` |

### `QueryResult`

Query result whose keys are the caller-supplied request IDs.

Flume does not publish a stable field schema for this resource. The model intentionally remains open and preserves every key returned by the API.

### `UsageSummary`

Water-usage totals in gallons for seven common time windows.

| Field | Type |
| --- | --- |
| `current_interval` | `Optional[float]` |
| `today` | `Optional[float]` |
| `week_to_date` | `Optional[float]` |
| `month_to_date` | `Optional[float]` |
| `last_60_min` | `Optional[float]` |
| `last_24_hrs` | `Optional[float]` |
| `last_30_days` | `Optional[float]` |

### `UsageSample`

One bucketed device-usage sample, with optional appliance breakdown.

| Field | Type |
| --- | --- |
| `datetime` | `Optional[str]` |
| `value` | `Optional[float]` |
| `types` | `Optional[Dict[str, float]]` |
| `predicted` | `Optional[bool]` |
| `previous` | `Optional['UsageSample']` |

### `CurrentFlow`

Current flow-rate reading.

| Field | Type |
| --- | --- |
| `active` | `bool` |
| `gpm` | `float` |
| `datetime` | `Optional[str]` |

### `ShutoffConfig`

Usage-alert shutoff configuration.

| Field | Type |
| --- | --- |
| `active` | `bool` |

### `UsageAlertSchedule`

Compact schedule association nested in a usage-alert rule.

| Field | Type |
| --- | --- |
| `schedule_id` | `Optional[ResourceId]` |
| `active` | `bool` |
| `name` | `str` |
| `description` | `str` |

### `ExpectedUsageConfig`

Expected water usage anchored to a previous leak.

| Field | Type |
| --- | --- |
| `anchor_category` | `str \| None` |
| `anchor_start_datetime` | `str \| None` |
| `created_datetime` | `str \| None` |
| `updated_datetime` | `str \| None` |
| `origin` | `str \| None` |
| `anchor_gpm` | `float \| None` |
| `anchor_leak_id` | `int \| None` |
| `duration_backstop` | `int` |
| `enabled` | `bool` |

### `UsageAlertRule`

Portal usage-alert rule, including portal-derived display helpers.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `device_id` | `Optional[ResourceId]` |
| `name` | `str` |
| `active` | `bool` |
| `flow_rate` | `float` |
| `duration` | `int` |
| `notify_every` | `int` |
| `advanced_low_flow` | `bool` |
| `notification_type` | `Optional[str]` |
| `shutoff_config` | `Optional[ShutoffConfig]` |
| `schedules` | `List[UsageAlertSchedule]` |
| `expected_usage_config` | `ExpectedUsageConfig \| None` |
| `descHTML` | `str` |
| `notifyHTML` | `str` |
| `duration_hour_min` | `Dict[str, int]` |
| `notify_every_day_hour` | `Dict[str, int]` |

### `Budget`

Daily, weekly, or monthly water budget.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `name` | `str` |
| `type` | `Optional[str]` |
| `value` | `Union[int, float]` |
| `thresholds` | `List[int]` |
| `actual` | `Optional[float]` |
| `start_date` | `Optional[str]` |
| `end_date` | `Optional[str]` |
| `recur_multiplier` | `Optional[int]` |
| `target` | `float` |
| `used` | `Optional[float]` |
| `remaining` | `Optional[float]` |
| `percentage_used` | `Optional[float]` |
| `is_over_budget` | `Optional[bool]` |
| `threshold_percentages` | `List[int]` |

### `SubscriptionAlertInfo`

Delivery target nested in a subscription, such as an email address.

| Field | Type |
| --- | --- |
| `type` | `str` |
| `info` | `str` |

### `Subscription`

Notification subscription or emergency contact.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `user_id` | `Optional[ResourceId]` |
| `alert_type` | `Optional[str]` |
| `alert_info` | `Optional[Union[str, SubscriptionAlertInfo]]` |
| `device_id` | `Optional[ResourceId]` |
| `notification_types` | `int` |
| `created_datetime` | `Optional[str]` |
| `updated_datetime` | `Optional[str]` |
| `emergency_contact` | `bool` |
| `contact_name` | `Optional[str]` |
| `unknown_notification_bits` | `int` |

### `DoNotAlertSchedule`

Portal Do Not Alert schedule.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `device_id` | `Optional[ResourceId]` |
| `name` | `str` |
| `description` | `str` |
| `currently_active` | `bool` |
| `start_time` | `str` |
| `end_time` | `str` |
| `last_start` | `str` |
| `last_end` | `str` |
| `next_start` | `str` |
| `next_end` | `str` |
| `span_types` | `List[str]` |
| `rrule_str` | `str` |
| `rrule_obj` | `'RecurrenceRule'` |
| `created_datetime` | `str` |
| `updated_datetime` | `Optional[str]` |

### `RecurrenceRule`

Recurrence fields returned in a Do Not Alert schedule.

| Field | Type |
| --- | --- |
| `tzid` | `str` |
| `dtstart` | `str` |
| `freq` | `str` |
| `interval` | `int` |
| `byweekday` | `List[str]` |
| `byhour` | `int` |
| `byminute` | `int` |
| `bysecond` | `int` |

### `LocationAccess`

Shared location access record.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `user_id` | `Optional[ResourceId]` |
| `location_id` | `Optional[ResourceId]` |
| `email_address` | `Optional[str]` |

### `IntegrationInfo`

Integration details reported by the device.

| Field | Type |
| --- | --- |
| `state` | `str \| None` |

### `Integration`

External device integration, including shutoff valves.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `type` | `Optional[str]` |
| `info` | `IntegrationInfo \| None` |
| `status` | `JSONValue` |
| `device_id` | `Optional[ResourceId]` |
| `state` | `str \| None` |

### `SpanDataPoint`

One time/value sample inside a portal water-usage span.

| Field | Type |
| --- | --- |
| `datetime` | `str` |
| `value` | `Union[int, float]` |

### `Span`

Water-usage span returned by the customer portal.

| Field | Type |
| --- | --- |
| `id` | `str` |
| `type` | `str` |
| `start` | `str` |
| `end` | `str` |
| `data` | `List[SpanDataPoint]` |
| `is_editable` | `bool` |
| `max_flowrate` | `float` |
| `mode_gpm` | `float` |
| `origin` | `str` |
| `total` | `float` |
| `value` | `float` |
| `version` | `str` |
| `duration` | `timedelta \| None` |
| `chart_data` | `list[SpanDataPoint]` |

### `MeterDefinition`

Meter model and compatibility for a brand and size.

| Field | Type |
| --- | --- |
| `id` | `int \| None` |
| `brand` | `str \| None` |
| `size` | `str \| None` |
| `model` | `str \| None` |
| `compatibility` | `str \| None` |
| `available_multipliers` | `str \| None` |
| `message` | `str \| None` |
| `url` | `str \| None` |

### `OrientationStatus`

Sensor orientation and any installation guidance.

| Field | Type |
| --- | --- |
| `oriented` | `str \| None` |
| `reason` | `str \| None` |
| `image` | `str \| None` |

### `CreatedResource`

Identifier returned when Flume creates a resource.

| Field | Type |
| --- | --- |
| `id` | `int \| None` |

### `IntegrationAuth`

Authorization returned by an integration provider.

| Field | Type |
| --- | --- |
| `access_token` | `str \| None` |
| `refresh_token` | `str \| None` |

### `IntegrationDevice`

A device offered by the integration provider for linking.

| Field | Type |
| --- | --- |
| `deviceId` | `str \| None` |
| `name` | `str \| None` |
| `type` | `str \| None` |
| `token` | `str \| None` |

### `IntegrationAuthorization`

Available devices and authorization for the product being linked.

| Field | Type |
| --- | --- |
| `auth` | `IntegrationAuth \| None` |
| `devices` | `list[IntegrationDevice]` |

### `IntegrationProduct`

Available integration and its setup links.

| Field | Type |
| --- | --- |
| `id` | `int \| None` |
| `name` | `str \| None` |
| `type` | `str \| None` |
| `authorize_url` | `str \| None` |
| `purchase_url` | `str \| None` |

### `PublicUrl`

Named link published by Flume.

| Field | Type |
| --- | --- |
| `name` | `str \| None` |
| `url` | `str \| None` |

### `CompatibilityCheck`

Whether to show the meter compatibility checker.

| Field | Type |
| --- | --- |
| `check_compatibility` | `bool` |

### `SpanType`

Available span classification metadata.

| Field | Type |
| --- | --- |
| `name` | `str` |
| `display_name` | `str` |
| `labeled_as` | `str` |
| `can_relabel` | `bool` |
| `can_view` | `bool` |
| `id` | `int \| None` |
| `value` | `int \| None` |
| `profile_name` | `str \| None` |
| `data_format` | `str \| None` |
| `subtypes` | `str \| None` |

### `UsageBreakdownCategory`

Aggregated usage for one span classification.

| Field | Type |
| --- | --- |
| `type` | `str` |
| `display_name` | `str` |
| `usage` | `float` |
| `percentage` | `float` |
| `span_count` | `int` |
| `rounded_percentage` | `int` |

### `UsageBreakdown`

Usage totals aggregated from classified events.

| Field | Type |
| --- | --- |
| `since_datetime` | `str` |
| `until_datetime` | `str` |
| `units` | `str` |
| `total_usage` | `float` |
| `categories` | `List[UsageBreakdownCategory]` |

### `LeakCategory`

Leak investigation guide and repair resources.

| Field | Type |
| --- | --- |
| `id` | `int \| None` |
| `leak_category` | `str \| None` |
| `display_name` | `str \| None` |
| `type` | `str \| None` |
| `header` | `str \| None` |
| `subheader` | `str \| None` |
| `image_url` | `str \| None` |
| `guide_url` | `str \| None` |
| `repair_tips_url` | `str \| None` |
| `is_precheck` | `bool \| None` |
| `force_category` | `bool \| None` |

### `LeakCategoryGroups`

Leak guides grouped by source.

| Field | Type |
| --- | --- |
| `indoor` | `list[LeakCategory]` |
| `outdoor` | `list[LeakCategory]` |
| `other` | `list[LeakCategory]` |

### `LeakFinder`

Initial checks and categorized guides for a location.

| Field | Type |
| --- | --- |
| `precheck_categories` | `list[LeakCategory]` |
| `general_categories` | `LeakCategoryGroups \| None` |

### `LeakFeedback`

Answers from the leak investigation questionnaire.

| Field | Type |
| --- | --- |
| `category` | `str \| None` |
| `classification` | `str \| None` |
| `discovery_time` | `str \| None` |
| `feedback` | `str \| None` |
| `flume_assisted` | `str \| None` |
| `is_damaging` | `str \| None` |
| `needs_plumber` | `str \| None` |
| `is_helpful` | `bool \| None` |

### `LeakEvent`

One interval within a leak report.

| Field | Type |
| --- | --- |
| `id` | `int \| None` |
| `start_datetime` | `str \| None` |
| `end_datetime` | `str \| None` |
| `gallons` | `str \| float \| None` |
| `gpm` | `str \| float \| None` |
| `total_gallons` | `str \| float \| None` |
| `total_gpm` | `str \| float \| None` |

### `LeakQuery`

Graph window supplied with a leak event.

| Field | Type |
| --- | --- |
| `since_datetime` | `str` |
| `until_datetime` | `str` |
| `bucket` | `Bucket \| None` |
| `group_multiplier` | `int` |
| `tz` | `str \| None` |
| `request_id` | `str \| None` |

### `Leak`

Current status or an individual smart leak event.

| Field | Type |
| --- | --- |
| `id` | `ResourceId \| None` |
| `leak_id` | `ResourceId \| None` |
| `device_id` | `ResourceId \| None` |
| `created_datetime` | `str \| None` |
| `start_datetime` | `str \| None` |
| `end_datetime` | `str \| None` |
| `total_gpm` | `str \| float \| None` |
| `total_gallons` | `str \| float \| None` |
| `recent_usage_query` | `LeakQuery \| None` |
| `expected_usage_config_enabled` | `bool` |
| `suppressed` | `bool` |
| `type` | `str \| None` |
| `version` | `str \| None` |
| `feedback_status` | `str \| None` |
| `event_rule_id` | `int \| None` |
| `bucket_count` | `int \| None` |
| `gallons` | `str \| float \| None` |
| `gpm` | `str \| float \| None` |
| `feedback` | `LeakFeedback \| None` |
| `whole_query` | `LeakQuery \| None` |
| `leak_events` | `list[LeakEvent]` |
| `active` | `bool` |
| `duration` | `timedelta \| None` |

### `PurchaseOption`

Device purchase option exposed by the customer portal.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `type` | `Optional[str]` |
| `link` | `Optional[str]` |
| `price` | `Optional[str]` |

### `Contact`

Flume support contact information.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `category` | `Optional[str]` |
| `type` | `Optional[str]` |
| `detail` | `Optional[str]` |

### `Insurer`

Insurer metadata returned by the root insurer list.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `name` | `str` |

### `ApiClient`

Personal API client displayed in the customer portal.

| Field | Type |
| --- | --- |
| `name` | `str \| None` |
| `secret` | `str \| None` |

### `ProService`

Local professional service listing displayed by the portal.

| Field | Type |
| --- | --- |
| `id` | `Optional[ResourceId]` |
| `name` | `str` |
| `description` | `str` |
| `discount` | `int` |
| `provider` | `str` |
| `url` | `str` |

### `AccuracyResult`

Meter-accuracy precheck or comparison result.

| Field | Type |
| --- | --- |
| `type` | `Optional[str]` |
| `title` | `Optional[str]` |
| `description` | `Optional[str]` |
| `accuracy` | `Optional[float]` |
| `since_url` | `Optional[str]` |
| `until_url` | `Optional[str]` |
| `reading_diff` | `Optional[float]` |
| `queried_diff` | `Optional[float]` |
| `can_check` | `bool` |
| `passed` | `bool \| None` |

### `LocationProfiles`

Appliance/profile metadata returned by ``/location-profiles``.

| Field | Type |
| --- | --- |
| `residents` | `Optional['LocationProfileField']` |
| `bathrooms` | `Optional['LocationProfileField']` |
| `indoor` | `List['LocationProfileField']` |
| `outdoor` | `List['LocationProfileField']` |

### `LocationProfileField`

One field descriptor returned by the root location-profile metadata.

| Field | Type |
| --- | --- |
| `field` | `str` |
| `display` | `str` |
| `default` | `JSONValue` |
