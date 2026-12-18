"""Portal-shaped Flume resource models.

The portal models are deliberately open rather than restrictive. Flume adds
fields over time, so known fields get typed/defaulted while every unrecognised
field is retained in the model and included by :meth:`to_dict`.
"""

from collections.abc import MutableMapping
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from math import floor
from typing import (
    ClassVar,
    Dict,
    Generic,
    Iterator,
    List,
    Mapping,
    Optional,
    Self,
    Sequence,
    Set,
    Type,
    TypeVar,
    Union,
)

from .errors import FlumeResponseError
from .semantics import (
    NotificationPreference,
    set_notification_preference_bit,
    unknown_notification_preference_bits,
)
from .types import Bucket, JSONDict, JSONValue, ResourceId

ResponseT = TypeVar("ResponseT")


ModelValue = Union[JSONValue, "FlumeModel", Sequence[Union[JSONValue, "FlumeModel"]]]


class FlumeModel(MutableMapping[str, ModelValue]):
    """Open resource model compatible with both attributes and mappings."""

    defaults: ClassVar[Dict[str, ModelValue]] = {}
    nested: ClassVar[Dict[str, Type["FlumeModel"]]] = {}
    _present_fields: Set[str]
    _extra_fields: Dict[str, ModelValue]

    def __init__(
        self,
        value: Optional[Mapping[str, ModelValue]] = None,
        **fields: ModelValue,
    ) -> None:
        source = dict(value or {})
        source.update(fields)
        object.__setattr__(self, "_present_fields", set(source))
        object.__setattr__(self, "_extra_fields", {})
        for key, default in self.defaults.items():
            object.__setattr__(self, key, deepcopy(default))
        for key, item in source.items():
            self[key] = item

    def __setattr__(self, key: str, value: ModelValue) -> None:
        if model := type(self).nested.get(key):
            value = modelize(value, model)
        if not key.startswith("_") and hasattr(type(self), key):
            descriptor = getattr(type(self), key)
            if isinstance(descriptor, property) and descriptor.fset is not None:
                object.__setattr__(self, key, value)
                return
            self._extra_fields[key] = value
        else:
            object.__setattr__(self, key, value)
        if key.startswith("_"):
            return
        present_fields = self.__dict__.get("_present_fields")
        if present_fields is not None:
            present_fields.add(key)

    def _is_present(self, key: str) -> bool:
        # In-place edits to omitted mutable defaults bypass __setattr__.
        if key in self._present_fields:
            return True
        default = type(self).defaults.get(key)
        return (
            isinstance(default, (list, dict))
            and self.__dict__.get(key, default) != default
        )

    def __delattr__(self, key: str) -> None:
        if (
            not key.startswith("_")
            and self._is_present(key)
            and key not in self._extra_fields
        ):
            del self[key]
        else:
            object.__delattr__(self, key)

    def __getitem__(self, key: str) -> ModelValue:
        if not self._is_present(key):
            raise KeyError(key)
        return (
            self._extra_fields[key] if key in self._extra_fields else self.__dict__[key]
        )

    def __setitem__(self, key: str, value: ModelValue) -> None:
        if key.startswith("_") or hasattr(type(self), key):
            self._extra_fields[key] = value
            self._present_fields.add(key)
        else:
            setattr(self, key, value)

    def setdefault(self, key: str, default: ModelValue = None) -> ModelValue:
        """Return the stored value after any nested model conversion."""
        if key not in self:
            self[key] = default
        return self[key]

    def __copy__(self) -> Self:
        clone = type(self).__new__(type(self))
        clone.__dict__.update(self.__dict__)
        clone._present_fields = self._present_fields.copy()
        clone._extra_fields = self._extra_fields.copy()
        return clone

    def __delitem__(self, key: str) -> None:
        if not self._is_present(key):
            raise KeyError(key)
        self._present_fields.discard(key)
        if key in self._extra_fields:
            del self._extra_fields[key]
        elif key in type(self).defaults:
            object.__setattr__(self, key, deepcopy(type(self).defaults[key]))
        else:
            object.__delattr__(self, key)

    def __iter__(self) -> Iterator[str]:
        return (
            key for key in (self.__dict__ | self._extra_fields) if self._is_present(key)
        )

    def __len__(self) -> int:
        return sum(1 for _ in self)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, FlumeModel):
            return self.to_dict() == other.to_dict()
        if isinstance(other, Mapping):
            return self.to_dict() == dict(other)
        return NotImplemented

    def to_dict(self) -> JSONDict:
        result: JSONDict = {}
        for key, value in self.items():
            if isinstance(value, FlumeModel):
                result[key] = value.to_dict()
            elif isinstance(value, Sequence) and not isinstance(value, str):
                result[key] = [
                    item.to_dict() if isinstance(item, FlumeModel) else deepcopy(item)
                    for item in value
                ]
            else:
                result[key] = deepcopy(value)
        return result

    def __repr__(self) -> str:
        return "{0}({1!r})".format(type(self).__name__, self.to_dict())


class FlumeResponse(FlumeModel, Generic[ResponseT]):
    """Flume response envelope with typed data and preserved metadata."""

    success: bool
    code: Optional[int]
    message: Optional[str]
    status_code: Optional[int]
    status_message: Optional[str]
    http_code: Optional[int]
    http_message: Optional[str]
    detailed: JSONValue
    data: Union[ResponseT, List[ResponseT], None]
    count: int
    pagination: Optional[JSONDict]

    defaults = {
        "success": False,
        "code": None,
        "message": None,
        "detailed": None,
        "data": [],
        "count": 0,
        "pagination": None,
    }

    def __init__(
        self,
        value: Optional[Mapping[str, ModelValue]] = None,
        model: Optional[Type[FlumeModel]] = None,
    ) -> None:
        super().__init__(value)
        if model is not None and self.data is not None:
            if not isinstance(self.data, (list, Mapping)):
                raise FlumeResponseError("Expected a resource or list of resources")
            object.__setattr__(self, "data", modelize(self.get("data", []), model))

    # Aliases are read through the original fields so serialization stays lossless.
    _aliases = {
        "status_code": "http_code",
        "http_code": "status_code",
        "status_message": "http_message",
        "http_message": "status_message",
    }

    def __getitem__(self, key: str) -> ModelValue:
        if key in self._aliases and key not in self._present_fields:
            key = self._aliases[key]
        return super().__getitem__(key)

    def __getattr__(self, key: str) -> ModelValue:
        if key in self._aliases:
            return self.get(key)
        raise AttributeError(key)

    @property
    def next_url(self) -> Optional[str]:
        pagination = self.pagination or {}
        value = pagination.get("next")
        return value if isinstance(value, str) else None

    @property
    def previous_url(self) -> Optional[str]:
        pagination = self.pagination or {}
        value = pagination.get("prev")
        return value if isinstance(value, str) else None


class User(FlumeModel):
    """Portal user resource."""

    id: Optional[ResourceId]
    email_address: str
    first_name: str
    last_name: str
    type: Optional[str]
    phone: Optional[str]
    status: Optional[str]
    signup_datetime: Optional[str]
    invalidate_datetime: Optional[str]
    plan: Optional["UserPlan"]
    referral_link: Optional[str]

    defaults = {
        "id": None,
        "email_address": "",
        "first_name": "",
        "last_name": "",
        "type": None,
        "phone": None,
        "status": None,
        "signup_datetime": None,
        "invalidate_datetime": None,
        "plan": None,
        "referral_link": None,
    }

    @property
    def name(self) -> str:
        return " ".join(
            part for part in (self.first_name, self.last_name) if part
        ).strip()


class UserPlan(FlumeModel):
    """Subscription/entitlement details returned with portal user reads."""

    entitlement: str
    expire_datetime: Optional[str]
    frequency: Optional[str]
    one_time_purchase: bool
    origin: str
    prev_origin: Optional[str]
    price: Optional[Union[int, float, str]]
    renews: bool
    subscribed: bool
    trial: bool

    defaults = {
        "entitlement": "",
        "expire_datetime": None,
        "frequency": None,
        "one_time_purchase": False,
        "origin": "",
        "prev_origin": None,
        "price": None,
        "renews": False,
        "subscribed": False,
        "trial": False,
    }


User.nested = {"plan": UserPlan}


class Coordinates(FlumeModel):
    """Latitude/longitude pair returned on portal location reads."""

    latitude: float
    longitude: float

    defaults = {"latitude": 0.0, "longitude": 0.0}


class LocationFeatures(FlumeModel):
    """Feature flags returned for a portal location."""

    compatible_meter: bool
    disaggregation: str
    free_batteries: str
    monthly_emails: bool
    use_profile_for_disag: bool

    defaults = {
        "compatible_meter": False,
        "disaggregation": "",
        "free_batteries": "",
        "monthly_emails": False,
        "use_profile_for_disag": False,
    }


DASHBOARD_INDOOR_TYPES = (
    "shower",
    "toilet",
    "softener",
    "dish_washer",
    "clothes_washer",
)


class ProfileAppliance(FlumeModel):
    """One appliance setting in a grouped household profile."""

    field: str
    display: str
    value: bool
    defaults = {"field": "", "display": "", "value": False}


class LocationProfile(FlumeModel):
    """Household fixture/profile values returned with portal locations."""

    indoor: list[ProfileAppliance]
    outdoor: list[ProfileAppliance]
    nested = {"indoor": ProfileAppliance, "outdoor": ProfileAppliance}
    residents: int
    bathrooms: int
    auto_fill_pool: bool
    bathtub: bool
    clothes_washer: bool
    dish_washer: bool
    drip_irrigation: bool
    evaporative_cooler: bool
    faucet: bool
    hose_irrigation: bool
    humidifier: bool
    ice_maker: bool
    manual_fill_pool: bool
    non_wifi_irrigation_controller: bool
    ro_system: bool
    shower: bool
    soaker_hose: bool
    sprinklers: bool
    toilet: bool
    water_softener: bool
    wifi_irrigation_controller: bool

    defaults = {
        "indoor": [],
        "outdoor": [],
        "residents": 0,
        "bathrooms": 0,
        "auto_fill_pool": False,
        "bathtub": False,
        "clothes_washer": False,
        "dish_washer": False,
        "drip_irrigation": False,
        "evaporative_cooler": False,
        "faucet": False,
        "hose_irrigation": False,
        "humidifier": False,
        "ice_maker": False,
        "manual_fill_pool": False,
        "non_wifi_irrigation_controller": False,
        "ro_system": False,
        "shower": False,
        "soaker_hose": False,
        "sprinklers": False,
        "toilet": False,
        "water_softener": False,
        "wifi_irrigation_controller": False,
    }


class LocationOrder(FlumeModel):
    """Order details, when Flume can match an installation to an order."""

    order_found: bool
    order_email_address: str | None
    order_number: int | None
    order_refund_amount: float | None
    order_shipping_address: str | None

    defaults = {
        "order_found": False,
        "order_email_address": None,
        "order_number": None,
        "order_refund_amount": None,
        "order_shipping_address": None,
    }


class ReferralSummary(FlumeModel):
    """Referral totals and links for the signed-in user."""

    referral_count: int
    monthly_referral_count: int
    share_url: str | None
    growsurf_url: str | None
    help_article: str | None

    defaults = {
        "referral_count": 0,
        "monthly_referral_count": 0,
        "share_url": None,
        "growsurf_url": None,
        "help_article": None,
    }


class DataTransferStatus(FlumeModel):
    """Progress of an existing location data transfer."""

    id: str | None
    status: str | None
    time_remaining: float | None
    time_remaining_string: str | None

    defaults = {
        "id": None,
        "status": None,
        "time_remaining": None,
        "time_remaining_string": None,
    }


class DeviceProblem(FlumeModel):
    """Location status message for the dashboard."""

    problem: str | None
    severity: str | None
    message: str | None
    link: str | None

    defaults = {
        "problem": None,
        "severity": None,
        "message": None,
        "link": None,
    }


class Location(FlumeModel):
    """Flume location/home resource."""

    id: Optional[ResourceId]
    user_id: Optional[ResourceId]
    name: str
    primary_location: bool
    address: Optional[str]
    address_2: Optional[str]
    city: Optional[str]
    state: Optional[str]
    postal_code: Optional[str]
    country: Optional[str]
    tz: Optional[str]
    installation: JSONValue
    insurer_id: Optional[ResourceId]
    building_type: Optional[str]
    away_mode: bool
    usage_profile: JSONValue
    coords: Optional[Coordinates]
    geo: Optional[Coordinates]
    features: Optional[LocationFeatures]
    has_irrigation: bool
    has_pool: bool
    profile: Optional[LocationProfile]
    status_messages: list[DeviceProblem]

    defaults = {
        "status_messages": [],
        "id": None,
        "user_id": None,
        "name": "",
        "primary_location": False,
        "address": None,
        "address_2": None,
        "city": None,
        "state": None,
        "postal_code": None,
        "country": None,
        "tz": None,
        "installation": None,
        "insurer_id": None,
        "building_type": None,
        "away_mode": False,
        "usage_profile": None,
        "coords": None,
        "geo": None,
        "features": None,
        "has_irrigation": False,
        "has_pool": False,
        "profile": None,
    }
    nested = {
        "status_messages": DeviceProblem,
        "coords": Coordinates,
        "geo": Coordinates,
        "features": LocationFeatures,
        "profile": LocationProfile,
    }

    @property
    def dashboard_appliances(self) -> list[str]:
        """Return available series from the portal's active appliance list and profile."""
        if self.features and self.features.disaggregation.lower() in {
            "off",
            "background",
            "disabled",
        }:
            return ["all"]
        profile = self.profile
        if (
            not self.features
            or not self.features.use_profile_for_disag
            or profile is None
        ):
            return ["all", "indoor", *DASHBOARD_INDOOR_TYPES, "outdoor"]
        if "indoor" in profile or "outdoor" in profile:
            inside = {a.field for a in profile.indoor if a.value}
            outside = {a.field for a in profile.outdoor if a.value}
        else:
            fields = {key for key, value in profile.items() if value is True}
            outside = fields & {
                "sprinklers",
                "hose_irrigation",
                "drip_irrigation",
                "soaker_hose",
                "wifi_irrigation_controller",
                "non_wifi_irrigation_controller",
                "manual_fill_pool",
                "auto_fill_pool",
            }
            inside = fields - outside
        if "water_softener" in inside:
            inside.add("softener")
        choices = ["all"]
        if outside:
            choices.append("outdoor")
        if inside:
            choices.append("indoor")
        choices.extend(key for key in DASHBOARD_INDOOR_TYPES if key in inside)
        return choices


class Device(FlumeModel):
    """Flume bridge or water-sensor device."""

    id: Optional[ResourceId]
    type: Optional[int]
    location_id: Optional[ResourceId]
    user_id: Optional[ResourceId]
    bridge_id: Optional[ResourceId]
    name: Optional[str]
    description: Optional[str]
    registered: Optional[bool]
    added_datetime: Optional[str]
    oriented: bool
    last_seen: str
    connected: bool
    battery_level: Optional[str]
    product: Optional[str]
    supports_ap: bool
    supports_bluetooth: bool
    user: Optional[User]
    location: Optional[Location]

    defaults = {
        "id": None,
        "type": None,
        "location_id": None,
        "user_id": None,
        "bridge_id": None,
        "name": None,
        "description": None,
        "registered": None,
        "added_datetime": None,
        "oriented": False,
        "last_seen": "",
        "connected": False,
        "battery_level": None,
        "product": None,
        "supports_ap": False,
        "supports_bluetooth": False,
        "user": None,
        "location": None,
    }
    nested = {"user": User, "location": Location}


class Notification(FlumeModel):
    """Portal notification resource."""

    id: Optional[ResourceId]
    device_id: Optional[ResourceId]
    user_id: Optional[ResourceId]
    type: Optional[int]
    message: str
    created_datetime: Optional[str]
    title: str
    read: bool
    extra: Optional["NotificationExtra"]
    event_rule: JSONValue
    event_rule_id: Optional[int]
    event_triggered: bool

    defaults = {
        "id": None,
        "device_id": None,
        "user_id": None,
        "type": None,
        "message": "",
        "created_datetime": None,
        "title": "",
        "read": False,
        "extra": None,
        "event_rule": None,
        "event_rule_id": None,
        "event_triggered": False,
    }


class NotificationQuery(FlumeModel):
    """Query metadata embedded in notification ``extra`` payloads."""

    device_id: List[ResourceId]
    bucket: str
    request_id: str
    since_datetime: str
    tz: str
    until_datetime: str
    operation: Optional[str]
    units: Optional[str]

    defaults = {
        "device_id": [],
        "bucket": "",
        "request_id": "",
        "since_datetime": "",
        "tz": "",
        "until_datetime": "",
        "operation": None,
        "units": None,
    }

    @property
    def duration_seconds(self) -> Optional[float]:
        """Return the query-window duration when both timestamps are parseable."""
        try:
            since = datetime.fromisoformat(self.since_datetime.replace("Z", "+00:00"))
            until = datetime.fromisoformat(self.until_datetime.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
        return max((until - since).total_seconds(), 0.0)

    @property
    def duration_minutes(self) -> Optional[float]:
        """Return the query-window duration in minutes."""
        seconds = self.duration_seconds
        return None if seconds is None else seconds / 60.0


class NotificationExtra(FlumeModel):
    """Known fields in the portal notification ``extra`` object."""

    advanced_low_flow: bool
    leak_id: ResourceId | None
    budget_start: Optional[str]
    budget_type: Optional[str]
    event_rule_name: Optional[str]
    percentage: Optional[int]
    query: Optional[NotificationQuery]

    defaults = {
        "advanced_low_flow": False,
        "leak_id": None,
        "budget_start": None,
        "budget_type": None,
        "event_rule_name": None,
        "percentage": None,
        "query": None,
    }
    nested = {"query": NotificationQuery}


Notification.nested = {"extra": NotificationExtra}


class UsageAlertQuery(FlumeModel):
    """Query window stored on a triggered usage-alert history item."""

    device_id: List[ResourceId]
    request_id: str
    bucket: str
    since_datetime: str
    until_datetime: str
    tz: str

    defaults = {
        "device_id": [],
        "request_id": "",
        "bucket": "",
        "since_datetime": "",
        "until_datetime": "",
        "tz": "",
    }

    @property
    def duration_minutes(self) -> Optional[float]:
        """Return alert-window duration in minutes when timestamps are parseable."""
        try:
            since = datetime.fromisoformat(self.since_datetime.replace("Z", "+00:00"))
            until = datetime.fromisoformat(self.until_datetime.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
        return max((until - since).total_seconds(), 0.0) / 60.0


class UsageAlert(FlumeModel):
    """Triggered usage-alert event."""

    id: Optional[ResourceId]
    device_id: Optional[ResourceId]
    triggered_datetime: Optional[str]
    flume_leak: bool
    query: Optional[UsageAlertQuery]
    event_rule_name: Optional[str]

    defaults = {
        "id": None,
        "device_id": None,
        "triggered_datetime": None,
        "flume_leak": False,
        "query": None,
        "event_rule_name": None,
    }
    nested = {"query": UsageAlertQuery}


class NotificationUsageDetail(FlumeModel):
    """Portal-style AVG re-query details for a usage-alert notification."""

    notification_id: Optional[ResourceId]
    device_id: Optional[ResourceId]
    request_id: str
    bucket: str
    since_datetime: str
    until_datetime: str
    tz: str
    units: str
    duration_minutes: Optional[float]
    average: Optional[float]
    average_gpm: Optional[float]
    samples: List[float]

    defaults = {
        "notification_id": None,
        "device_id": None,
        "request_id": "",
        "bucket": "",
        "since_datetime": "",
        "until_datetime": "",
        "tz": "",
        "units": "GALLONS",
        "duration_minutes": None,
        "average": None,
        "average_gpm": None,
        "samples": [],
    }


class QueryResult(FlumeModel):
    """Query result whose keys are the caller-supplied request IDs."""


class UsageSummary(FlumeModel):
    """Water-usage totals in gallons for seven common time windows."""

    current_interval: Optional[float]
    today: Optional[float]
    week_to_date: Optional[float]
    month_to_date: Optional[float]
    last_60_min: Optional[float]
    last_24_hrs: Optional[float]
    last_30_days: Optional[float]

    defaults = {
        "current_interval": None,
        "today": None,
        "week_to_date": None,
        "month_to_date": None,
        "last_60_min": None,
        "last_24_hrs": None,
        "last_30_days": None,
    }


class UsageSample(FlumeModel):
    """One bucketed device-usage sample, with optional appliance breakdown."""

    datetime: Optional[str]
    value: Optional[float]
    types: Optional[Dict[str, float]]
    predicted: Optional[bool]

    previous: Optional["UsageSample"]

    defaults = {
        "datetime": None,
        "value": None,
        "types": None,
        "predicted": None,
        "previous": None,
    }

    def chart_values(self, *appliances: str) -> dict[str, float]:
        """Split a bucket into the selected, non-overlapping dashboard series."""
        if self.value is None:
            raise ValueError("A dashboard bucket needs a total value")
        selected = dict.fromkeys((key.lower() for key in appliances), 0.0) or {
            "all": 0.0
        }
        if selected.keys() - {"all", "indoor", "outdoor", *DASHBOARD_INDOOR_TYPES}:
            raise ValueError("Unsupported dashboard series")
        types = {key.lower(): value for key, value in (self.types or {}).items()}
        for key in selected:
            if key not in {"indoor", "outdoor", "all"}:
                selected[key] = types.get(key, 0.0)
        outdoor = types.get("outdoor", 0.0)
        if "indoor" in selected:
            selected["indoor"] = (
                self.value
                - outdoor
                - sum(selected.get(key, 0.0) for key in DASHBOARD_INDOOR_TYPES)
            )
        if "outdoor" in selected:
            selected["outdoor"] = outdoor
        if "all" in selected:
            selected["all"] = self.value - sum(selected.values())
        return {key: max(0.0, value) for key, value in selected.items()}


UsageSample.nested = {"previous": UsageSample}


class CurrentFlow(FlumeModel):
    """Current flow-rate reading."""

    active: bool
    gpm: float
    datetime: Optional[str]

    defaults = {"active": False, "gpm": 0.0, "datetime": None}


class ShutoffConfig(FlumeModel):
    """Usage-alert shutoff configuration."""

    active: bool

    defaults = {"active": False}


class UsageAlertSchedule(FlumeModel):
    """Compact schedule association nested in a usage-alert rule."""

    schedule_id: Optional[ResourceId]
    active: bool
    name: str
    description: str

    defaults = {
        "schedule_id": None,
        "active": False,
        "name": "",
        "description": "",
    }


class ExpectedUsageConfig(FlumeModel):
    """Expected water usage anchored to a previous leak."""

    anchor_category: str | None
    anchor_start_datetime: str | None
    created_datetime: str | None
    updated_datetime: str | None
    origin: str | None
    anchor_gpm: float | None
    anchor_leak_id: int | None
    duration_backstop: int
    enabled: bool

    defaults = {
        "anchor_category": None,
        "anchor_start_datetime": None,
        "created_datetime": None,
        "updated_datetime": None,
        "origin": None,
        "anchor_gpm": None,
        "anchor_leak_id": None,
        "duration_backstop": 0,
        "enabled": False,
    }


class UsageAlertRule(FlumeModel):
    """Portal usage-alert rule, including portal-derived display helpers."""

    id: Optional[ResourceId]
    device_id: Optional[ResourceId]
    name: str
    active: bool
    flow_rate: float
    duration: int
    notify_every: int
    advanced_low_flow: bool
    notification_type: Optional[str]
    shutoff_config: Optional[ShutoffConfig]
    schedules: List[UsageAlertSchedule]
    expected_usage_config: ExpectedUsageConfig | None
    descHTML: str
    notifyHTML: str

    defaults = {
        "id": None,
        "device_id": None,
        "name": "",
        "active": False,
        "flow_rate": 0.0,
        "duration": 0,
        "notify_every": 0,
        "advanced_low_flow": False,
        "notification_type": None,
        "shutoff_config": None,
        "schedules": [],
        "expected_usage_config": None,
        "descHTML": "",
        "notifyHTML": "",
    }
    nested = {
        "shutoff_config": ShutoffConfig,
        "schedules": UsageAlertSchedule,
        "expected_usage_config": ExpectedUsageConfig,
    }

    @property
    def duration_hour_min(self) -> Dict[str, int]:
        return {"hour": self.duration // 60, "min": self.duration % 60}

    @duration_hour_min.setter
    def duration_hour_min(self, value: Mapping[str, int]) -> None:
        self.duration = 60 * value["hour"] + value["min"]

    @property
    def notify_every_day_hour(self) -> Dict[str, int]:
        return {
            "day": self.notify_every // (60 * 24),
            "hour": (self.notify_every // 60) % 24,
        }

    @notify_every_day_hour.setter
    def notify_every_day_hour(self, value: Mapping[str, int]) -> None:
        self.notify_every = 24 * value["day"] * 60 + 60 * value["hour"]


class Budget(FlumeModel):
    """Daily, weekly, or monthly water budget."""

    id: Optional[ResourceId]
    name: str
    type: Optional[str]
    value: Union[int, float]
    thresholds: List[int]
    actual: Optional[float]
    start_date: Optional[str]
    end_date: Optional[str]
    recur_multiplier: Optional[int]

    defaults = {
        "id": None,
        "name": "",
        "type": None,
        "value": 0.0,
        "thresholds": [],
        "actual": None,
        "start_date": None,
        "end_date": None,
        "recur_multiplier": None,
    }

    @property
    def target(self) -> float:
        """Return the configured budget target as a float."""
        return float(self.value)

    @property
    def used(self) -> Optional[float]:
        """Return usage accumulated in the budget period, when reported."""
        return None if self.actual is None else float(self.actual)

    @property
    def remaining(self) -> Optional[float]:
        """Return target minus actual usage; negative values indicate overage."""
        if self.actual is None:
            return None
        return self.target - float(self.actual)

    @property
    def percentage_used(self) -> Optional[float]:
        """Return actual usage as a percentage of the configured target."""
        if self.actual is None or self.target <= 0:
            return None
        return (float(self.actual) / self.target) * 100.0

    @property
    def is_over_budget(self) -> Optional[bool]:
        """Return whether actual usage exceeds the target, when actual is known."""
        if self.actual is None:
            return None
        return float(self.actual) > self.target

    @property
    def threshold_percentages(self) -> List[int]:
        """Convert absolute API thresholds back to portal-style percentages."""
        if self.target <= 0:
            return []
        return [
            int(floor(float(value) / self.target * 100.0 + 0.5))
            for value in self.thresholds
        ]


class SubscriptionAlertInfo(FlumeModel):
    """Delivery target nested in a subscription, such as an email address."""

    type: str
    info: str

    defaults = {"type": "", "info": ""}


class Subscription(FlumeModel):
    """Notification subscription or emergency contact."""

    id: Optional[ResourceId]
    user_id: Optional[ResourceId]
    alert_type: Optional[str]
    alert_info: Optional[Union[str, SubscriptionAlertInfo]]
    device_id: Optional[ResourceId]
    notification_types: int
    created_datetime: Optional[str]
    updated_datetime: Optional[str]
    emergency_contact: bool
    contact_name: Optional[str]

    defaults = {
        "id": None,
        "user_id": None,
        "alert_type": None,
        "alert_info": None,
        "device_id": None,
        "notification_types": 0,
        "created_datetime": None,
        "updated_datetime": None,
        "emergency_contact": False,
        "contact_name": None,
    }

    nested = {"alert_info": SubscriptionAlertInfo}

    @property
    def unknown_notification_bits(self) -> int:
        """Return live subscription bits unnamed by the current portal bundle."""
        return unknown_notification_preference_bits(self.notification_types)

    def has_notification_type(
        self, notification_type: Union[int, NotificationPreference]
    ) -> bool:
        return bool(self.notification_types & int(notification_type))

    def enable_notification_type(
        self, notification_type: Union[int, NotificationPreference]
    ) -> None:
        self.notification_types |= int(notification_type)

    def disable_notification_type(
        self, notification_type: Union[int, NotificationPreference]
    ) -> None:
        self.notification_types &= ~int(notification_type)

    def set_notification_preference(
        self, preference: NotificationPreference, enabled: bool
    ) -> int:
        """Toggle one known bit in-place while retaining unknown subscription bits."""
        self.notification_types = set_notification_preference_bit(
            self.notification_types, preference, enabled
        )
        return self.notification_types


class DoNotAlertSchedule(FlumeModel):
    """Portal Do Not Alert schedule."""

    id: Optional[ResourceId]
    device_id: Optional[ResourceId]
    name: str
    description: str
    currently_active: bool
    start_time: str
    end_time: str
    last_start: str
    last_end: str
    next_start: str
    next_end: str
    span_types: List[str]
    rrule_str: str
    rrule_obj: "RecurrenceRule"
    created_datetime: str
    updated_datetime: Optional[str]

    defaults = {
        "id": None,
        "device_id": None,
        "name": "",
        "description": "",
        "currently_active": False,
        "start_time": "",
        "end_time": "",
        "last_start": "",
        "last_end": "",
        "next_start": "",
        "next_end": "",
        "span_types": [],
        "rrule_str": "",
        "rrule_obj": None,
        "created_datetime": "",
        "updated_datetime": None,
    }


class RecurrenceRule(FlumeModel):
    """Recurrence fields returned in a Do Not Alert schedule."""

    tzid: str
    dtstart: str
    freq: str
    interval: int
    byweekday: List[str]
    byhour: int
    byminute: int
    bysecond: int

    defaults = {
        "tzid": "",
        "dtstart": "",
        "freq": "",
        "interval": 0,
        "byweekday": [],
        "byhour": 0,
        "byminute": 0,
        "bysecond": 0,
    }


DoNotAlertSchedule.nested = {"rrule_obj": RecurrenceRule}


class LocationAccess(FlumeModel):
    """Shared location access record."""

    id: Optional[ResourceId]
    user_id: Optional[ResourceId]
    location_id: Optional[ResourceId]
    email_address: Optional[str]

    defaults = {
        "id": None,
        "user_id": None,
        "location_id": None,
        "email_address": None,
    }


class IntegrationInfo(FlumeModel):
    """Integration details reported by the device."""

    state: str | None

    defaults = {"state": None}


class Integration(FlumeModel):
    """External device integration, including shutoff valves."""

    id: Optional[ResourceId]
    type: Optional[str]
    info: IntegrationInfo | None
    status: JSONValue
    device_id: Optional[ResourceId]

    defaults = {
        "id": None,
        "type": None,
        "info": None,
        "status": None,
        "device_id": None,
    }

    nested = {"info": IntegrationInfo}

    @property
    def state(self) -> str | None:
        """Read the reported valve state, including legacy flat responses."""
        if self.info is not None and "state" in self.info:
            return self.info.state
        state = self.get("state")
        return state if isinstance(state, str) else None


class SpanDataPoint(FlumeModel):
    """One time/value sample inside a portal water-usage span."""

    datetime: str
    value: Union[int, float]

    defaults = {
        "datetime": "",
        "value": 0.0,
    }


class Span(FlumeModel):
    """Water-usage span returned by the customer portal."""

    id: str
    type: str
    start: str
    end: str
    data: List[SpanDataPoint]
    is_editable: bool
    max_flowrate: float
    mode_gpm: float
    origin: str
    total: float
    value: float
    version: str

    defaults = {
        "id": "",
        "type": "",
        "start": "",
        "end": "",
        "data": [],
        "is_editable": False,
        "max_flowrate": 0.0,
        "mode_gpm": 0.0,
        "origin": "",
        "total": 0.0,
        "value": 0.0,
        "version": "",
    }

    @property
    def duration(self) -> timedelta | None:
        """Return the elapsed event time when both timestamps are valid."""
        try:
            elapsed = datetime.fromisoformat(self.end) - datetime.fromisoformat(
                self.start
            )
        except (TypeError, ValueError):
            return None
        return elapsed if elapsed >= timedelta() else None

    @property
    def chart_data(self) -> list[SpanDataPoint]:
        """Average consecutive event readings without modifying the source series."""
        duration = self.duration
        size = 6 if duration is not None and duration <= timedelta(minutes=1) else 12
        points = []
        for offset in range(0, len(self.data), size):
            group = self.data[offset : offset + size]
            points.append(
                SpanDataPoint(
                    {
                        "datetime": group[0].datetime,
                        "value": sum(item.value for item in group) / len(group),
                    }
                )
            )
        return points


Span.nested = {"data": SpanDataPoint}


class MeterDefinition(FlumeModel):
    """Meter model and compatibility for a brand and size."""

    id: int | None
    brand: str | None
    size: str | None
    model: str | None
    compatibility: str | None
    available_multipliers: str | None
    message: str | None
    url: str | None

    defaults = {
        "id": None,
        "brand": None,
        "size": None,
        "model": None,
        "compatibility": None,
        "available_multipliers": None,
        "message": None,
        "url": None,
    }


class MeterInfo(MeterDefinition):
    """Compatibility result or uploaded meter details."""

    location_id: int | None
    visibility: str | None
    image: str | None
    text: list[str]

    defaults = {
        **MeterDefinition.defaults,
        "location_id": None,
        "visibility": None,
        "image": None,
        "text": [],
    }


class OrientationStatus(FlumeModel):
    """Sensor orientation and any installation guidance."""

    oriented: str | None
    reason: str | None
    image: str | None

    defaults = {
        "oriented": None,
        "reason": None,
        "image": None,
    }


class CreatedResource(FlumeModel):
    """Identifier returned when Flume creates a resource."""

    id: int | None

    defaults = {"id": None}


class IntegrationAuth(FlumeModel):
    """Authorization returned by an integration provider."""

    access_token: str | None
    refresh_token: str | None

    defaults = {"access_token": None, "refresh_token": None}

    def __repr__(self) -> str:
        return "IntegrationAuth(...)"


class IntegrationDevice(FlumeModel):
    """A device offered by the integration provider for linking."""

    deviceId: str | None
    name: str | None
    type: str | None
    token: str | None

    defaults = {"deviceId": None, "name": None, "type": None, "token": None}

    def __repr__(self) -> str:
        return f"IntegrationDevice(name={self.name!r}, type={self.type!r})"


class IntegrationAuthorization(FlumeModel):
    """Available devices and authorization for the product being linked."""

    auth: IntegrationAuth | None
    devices: list[IntegrationDevice]

    defaults = {"auth": None, "devices": []}
    nested = {"auth": IntegrationAuth, "devices": IntegrationDevice}

    def __repr__(self) -> str:
        return f"IntegrationAuthorization(devices={self.devices!r})"


class IntegrationProduct(FlumeModel):
    """Available integration and its setup links."""

    id: int | None
    name: str | None
    type: str | None
    authorize_url: str | None
    purchase_url: str | None

    defaults = {
        "id": None,
        "name": None,
        "type": None,
        "authorize_url": None,
        "purchase_url": None,
    }


class PublicUrl(FlumeModel):
    """Named link published by Flume."""

    name: str | None
    url: str | None

    defaults = {
        "name": None,
        "url": None,
    }


class CompatibilityCheck(FlumeModel):
    """Whether to show the meter compatibility checker."""

    check_compatibility: bool

    defaults = {
        "check_compatibility": False,
    }


class SpanType(FlumeModel):
    """Available span classification metadata."""

    name: str
    display_name: str
    labeled_as: str
    can_relabel: bool
    can_view: bool
    id: int | None
    value: int | None
    profile_name: str | None
    data_format: str | None
    subtypes: str | None

    defaults = {
        "id": None,
        "value": None,
        "profile_name": None,
        "data_format": None,
        "subtypes": None,
        "name": "",
        "display_name": "",
        "labeled_as": "",
        "can_relabel": False,
        "can_view": False,
    }


class UsageBreakdownCategory(FlumeModel):
    """Aggregated usage for one span classification."""

    type: str
    display_name: str
    usage: float
    percentage: float
    span_count: int

    defaults = {
        "type": "",
        "display_name": "",
        "usage": 0.0,
        "percentage": 0.0,
        "span_count": 0,
    }

    @property
    def rounded_percentage(self) -> int:
        """Return the whole-number percentage used by the portal dashboard."""
        return int(round(self.percentage))


class UsageBreakdown(FlumeModel):
    """Usage totals aggregated from classified events."""

    since_datetime: str
    until_datetime: str
    units: str
    total_usage: float
    categories: List[UsageBreakdownCategory]

    defaults = {
        "since_datetime": "",
        "until_datetime": "",
        "units": "gallons",
        "total_usage": 0.0,
        "categories": [],
    }
    nested = {"categories": UsageBreakdownCategory}

    def category(self, span_type: str) -> Optional[UsageBreakdownCategory]:
        """Return one classification by its API span type."""
        normalized = span_type.upper()
        return next(
            (category for category in self.categories if category.type == normalized),
            None,
        )


class LeakCategory(FlumeModel):
    """Leak investigation guide and repair resources."""

    id: int | None
    leak_category: str | None
    display_name: str | None
    type: str | None
    header: str | None
    subheader: str | None
    image_url: str | None
    guide_url: str | None
    repair_tips_url: str | None
    is_precheck: bool | None
    force_category: bool | None

    defaults = {
        "id": None,
        "leak_category": None,
        "display_name": None,
        "type": None,
        "header": None,
        "subheader": None,
        "image_url": None,
        "guide_url": None,
        "repair_tips_url": None,
        "is_precheck": None,
        "force_category": None,
    }


class LeakCategoryGroups(FlumeModel):
    """Leak guides grouped by source."""

    indoor: list[LeakCategory]
    outdoor: list[LeakCategory]
    other: list[LeakCategory]

    defaults = {
        "indoor": [],
        "outdoor": [],
        "other": [],
    }
    nested = {
        "indoor": LeakCategory,
        "outdoor": LeakCategory,
        "other": LeakCategory,
    }


class LeakFinder(FlumeModel):
    """Initial checks and categorized guides for a location."""

    precheck_categories: list[LeakCategory]
    general_categories: LeakCategoryGroups | None

    defaults = {
        "precheck_categories": [],
        "general_categories": None,
    }
    nested = {
        "precheck_categories": LeakCategory,
        "general_categories": LeakCategoryGroups,
    }


class LeakFeedback(FlumeModel):
    """Answers from the leak investigation questionnaire."""

    category: str | None
    classification: str | None
    discovery_time: str | None
    feedback: str | None
    flume_assisted: str | None
    is_damaging: str | None
    needs_plumber: str | None
    is_helpful: bool | None

    defaults = {
        "category": None,
        "classification": None,
        "discovery_time": None,
        "feedback": None,
        "flume_assisted": None,
        "is_damaging": None,
        "needs_plumber": None,
        "is_helpful": None,
    }


class LeakEvent(FlumeModel):
    """One interval within a leak report."""

    id: int | None
    start_datetime: str | None
    end_datetime: str | None
    gallons: str | float | None
    gpm: str | float | None
    total_gallons: str | float | None
    total_gpm: str | float | None

    defaults = {
        "id": None,
        "start_datetime": None,
        "end_datetime": None,
        "gallons": None,
        "gpm": None,
        "total_gallons": None,
        "total_gpm": None,
    }


class LeakQuery(FlumeModel):
    """Graph window supplied with a leak event."""

    since_datetime: str
    until_datetime: str
    bucket: Bucket | None
    group_multiplier: int
    tz: str | None
    request_id: str | None

    defaults = {
        "request_id": None,
        "since_datetime": "",
        "until_datetime": "",
        "bucket": None,
        "group_multiplier": 1,
        "tz": None,
    }


class Leak(FlumeModel):
    """Current status or an individual smart leak event."""

    id: ResourceId | None
    leak_id: ResourceId | None
    device_id: ResourceId | None
    created_datetime: str | None
    start_datetime: str | None
    end_datetime: str | None
    total_gpm: str | float | None
    total_gallons: str | float | None
    recent_usage_query: LeakQuery | None
    expected_usage_config_enabled: bool
    suppressed: bool
    type: str | None
    version: str | None
    feedback_status: str | None
    event_rule_id: int | None
    bucket_count: int | None
    gallons: str | float | None
    gpm: str | float | None
    feedback: LeakFeedback | None
    whole_query: LeakQuery | None
    leak_events: list[LeakEvent]

    defaults = {
        "type": None,
        "version": None,
        "feedback_status": None,
        "event_rule_id": None,
        "bucket_count": None,
        "gallons": None,
        "gpm": None,
        "feedback": None,
        "whole_query": None,
        "leak_events": [],
        "id": None,
        "leak_id": None,
        "device_id": None,
        "created_datetime": None,
        "start_datetime": None,
        "end_datetime": None,
        "total_gpm": None,
        "total_gallons": None,
        "recent_usage_query": None,
        "expected_usage_config_enabled": False,
        "suppressed": False,
    }
    nested = {
        "feedback": LeakFeedback,
        "whole_query": LeakQuery,
        "leak_events": LeakEvent,
        "recent_usage_query": LeakQuery,
    }

    @property
    def active(self) -> bool:
        """Respect explicit status and distinguish a null end from an omitted end."""
        if "active" in self:
            return self["active"] is True
        return "end_datetime" in self and self.end_datetime is None

    @property
    def duration(self) -> timedelta | None:
        """Elapsed time for an ongoing or completed leak with known timestamps."""
        if not self.start_datetime or (not self.end_datetime and not self.active):
            return None
        try:
            start = datetime.fromisoformat(self.start_datetime)
            if self.end_datetime:
                end = datetime.fromisoformat(self.end_datetime)
            elif start.tzinfo is not None:
                end = datetime.now(timezone.utc)
            else:
                return None
            return end - start if end >= start else None
        except (TypeError, ValueError):
            return None


class PurchaseOption(FlumeModel):
    """Device purchase option exposed by the customer portal."""

    id: Optional[ResourceId]
    type: Optional[str]
    link: Optional[str]
    price: Optional[str]

    defaults = {
        "id": None,
        "type": None,
        "link": None,
        "price": None,
    }


class Contact(FlumeModel):
    """Flume support contact information."""

    id: Optional[ResourceId]
    category: Optional[str]
    type: Optional[str]
    detail: Optional[str]

    defaults = {"id": None, "category": None, "type": None, "detail": None}


class Insurer(FlumeModel):
    """Insurer metadata returned by the root insurer list."""

    id: Optional[ResourceId]
    name: str

    defaults = {"id": None, "name": ""}


class ApiClient(FlumeModel):
    """Personal API client displayed in the customer portal."""

    name: str | None
    secret: str | None

    defaults = {"name": None, "secret": None}

    def __repr__(self) -> str:
        return f"ApiClient(name={self.name!r})"


class ProService(FlumeModel):
    """Local professional service listing displayed by the portal."""

    id: Optional[ResourceId]
    name: str
    description: str
    discount: int
    provider: str
    url: str

    defaults = {
        "id": None,
        "name": "",
        "description": "",
        "discount": 0,
        "provider": "",
        "url": "",
    }


class AccuracyResult(FlumeModel):
    """Meter-accuracy precheck or comparison result."""

    type: Optional[str]
    title: Optional[str]
    description: Optional[str]
    accuracy: Optional[float]
    since_url: Optional[str]
    until_url: Optional[str]
    reading_diff: Optional[float]
    queried_diff: Optional[float]

    defaults = {
        "type": None,
        "title": None,
        "description": None,
        "accuracy": None,
        "since_url": None,
        "until_url": None,
        "reading_diff": None,
        "queried_diff": None,
    }

    @property
    def can_check(self) -> bool:
        """Whether the portal precheck permits a meter comparison."""
        return self.type == "ACCURACY"

    @property
    def passed(self) -> bool | None:
        """Whether the measured difference falls within the portal's 15% tolerance."""
        return None if self.accuracy is None else abs(self.accuracy) <= 0.15


class LocationProfiles(FlumeModel):
    """Appliance/profile metadata returned by ``/location-profiles``."""

    residents: Optional["LocationProfileField"]
    bathrooms: Optional["LocationProfileField"]
    indoor: List["LocationProfileField"]
    outdoor: List["LocationProfileField"]

    defaults = {"residents": None, "bathrooms": None, "indoor": [], "outdoor": []}


class LocationProfileField(FlumeModel):
    """One field descriptor returned by the root location-profile metadata."""

    field: str
    display: str
    default: JSONValue

    defaults = {"field": "", "display": "", "default": None}


LocationProfiles.nested = {
    "residents": LocationProfileField,
    "bathrooms": LocationProfileField,
    "indoor": LocationProfileField,
    "outdoor": LocationProfileField,
}


def modelize(value: ModelValue, model: type[FlumeModel] | None) -> ModelValue:
    """Convert API data to one model or a list of models."""
    if model is None:
        return value
    if isinstance(value, list):
        resources = []
        for item in value:
            if not isinstance(item, Mapping):
                raise FlumeResponseError(f"Expected a {model.__name__} object")
            resources.append(item if isinstance(item, model) else model(item))
        return resources
    if isinstance(value, Mapping) and not isinstance(value, model):
        return model(value)
    return value
