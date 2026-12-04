"""Retrieve data from Flume API."""

import sys
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Union, cast

from requests import Session

from .auth import FlumeAuth, FlumePortalAuth  # noqa: WPS300
from .client import FlumeClient  # noqa: WPS300
from .constants import (  # noqa: WPS300
    CONST_OPERATION,
    CONST_UNIT_OF_MEASUREMENT,
    DEFAULT_TIMEOUT,
)
from .types import (
    JSONDict,
    QueryPayload,
    QuerySpec,
    QueryValues,
    ResourceId,
)  # noqa: WPS300
from .utils import (  # noqa: WPS300
    format_start_month,
    format_start_today,
    format_start_week,
    format_time,
)

if sys.version_info >= (3, 9):
    from zoneinfo import ZoneInfo  # noqa: WPS433
else:  # pragma: no cover - exercised on Python 3.8
    from backports.zoneinfo import ZoneInfo  # noqa: WPS433,WPS440


class FlumeData:
    """Get the latest data and update the states."""

    def __init__(  # noqa: WPS211
        self,
        flume_auth: Union[FlumeAuth, FlumePortalAuth],
        device_id: ResourceId,
        device_tz: str,
        scan_interval: timedelta = timedelta(minutes=60),
        update_on_init: bool = True,
        http_session: Optional[Session] = None,
        timeout: float = DEFAULT_TIMEOUT,
        query_payload: Optional[QueryPayload] = None,
        units: str = CONST_UNIT_OF_MEASUREMENT,
    ) -> None:
        """

        Initialize the data object.

        Args:
            flume_auth: Authentication object.
            device_id: flume device id.
            device_tz: timezone of device
            scan_interval: duration of scan, ex: 60 minutes.
            update_on_init: update on initialization.
            http_session: Requests Session()
            timeout: Requests timeout.
            query_payload: Specific query_payload to request for device.
            units: Unit of measurement for default queries.

        """
        self._timeout: float = timeout
        self._flume_auth: Union[FlumeAuth, FlumePortalAuth] = flume_auth
        self._scan_interval: timedelta = scan_interval
        self._units = units.upper()
        self.device_id: ResourceId = device_id
        self.device_tz: str = device_tz
        self.values: QueryValues = {}  # noqa: WPS110
        self.samples: Dict[str, List[JSONDict]] = {}
        self._uses_default_query_payload = query_payload is None
        if query_payload is None:
            self.query_payload = self.generate_api_query_payload(
                self._scan_interval,
                device_tz,
                units=self._units,
            )
        else:
            self.query_payload = query_payload
        if http_session is None:
            self._http_session: Session = Session()
        else:
            self._http_session = http_session
        if update_on_init:
            self.update()

    def update(self) -> None:
        """Fetch current data from Flume."""
        self.update_force()

    def update_force(self) -> None:
        """Fetch current data from Flume."""
        if self._uses_default_query_payload:
            self.query_payload = self.generate_api_query_payload(
                self._scan_interval,
                self.device_tz,
                units=self._units,
            )
        query_keys = [query["request_id"] for query in self.query_payload["queries"]]

        client = FlumeClient(
            self._flume_auth,
            http_session=self._http_session,
            timeout=self._timeout,
        )
        results = client.portal_query(
            self.device_id, cast(JSONDict, self.query_payload)
        )
        responses = results[0].to_dict()
        samples = {key: cast(List[JSONDict], responses[key]) for key in query_keys}
        values: QueryValues = {
            key: cast(Optional[float], rows[0]["value"]) if len(rows) == 1 else None
            for key, rows in samples.items()
        }
        self.samples = samples
        self.values = values

    @classmethod
    def generate_api_query_payload(
        cls,
        scan_interval: timedelta,
        device_tz: str,
        units: str = CONST_UNIT_OF_MEASUREMENT,
    ) -> QueryPayload:
        """Generate API Query payload to support getting data from Flume API.

        Args:
            scan_interval (_type_): Interval to scan.
            device_tz (_type_): Time Zone of Flume device.
            units: Flume API units.

        Returns:
            JSON: API Query to retrieve API details.
        """
        _ = cls
        units = units.upper()
        if units not in ("GALLONS", "LITERS", "CUBIC_FEET", "CUBIC_METERS"):
            raise ValueError(f"Unsupported Flume unit: {units}")
        datetime_localtime = datetime.now(timezone.utc).astimezone(ZoneInfo(device_tz))

        queries: List[QuerySpec] = [
            {
                "request_id": "current_interval",
                "bucket": "MIN",
                "since_datetime": format_time(
                    (datetime_localtime - scan_interval).replace(second=0),
                ),
                "until_datetime": format_time(datetime_localtime.replace(second=0)),
                "operation": CONST_OPERATION,
                "units": units,
            },
            {
                "request_id": "today",
                "bucket": "DAY",
                "since_datetime": format_start_today(datetime_localtime),
                "until_datetime": format_time(datetime_localtime),
                "operation": CONST_OPERATION,
                "units": units,
            },
            {
                "request_id": "week_to_date",
                "bucket": "DAY",
                "since_datetime": format_start_week(datetime_localtime),
                "until_datetime": format_time(datetime_localtime),
                "operation": CONST_OPERATION,
                "units": units,
            },
            {
                "request_id": "month_to_date",
                "bucket": "MON",
                "since_datetime": format_start_month(datetime_localtime),
                "until_datetime": format_time(datetime_localtime),
                "units": units,
            },
            {
                "request_id": "last_60_min",
                "bucket": "MIN",
                "since_datetime": format_time(
                    datetime_localtime - timedelta(minutes=60),
                ),
                "until_datetime": format_time(datetime_localtime),
                "operation": CONST_OPERATION,
                "units": units,
            },
            {
                "request_id": "last_24_hrs",
                "bucket": "HR",
                "since_datetime": format_time(datetime_localtime - timedelta(hours=24)),
                "until_datetime": format_time(datetime_localtime),
                "operation": CONST_OPERATION,
                "units": units,
            },
            {
                "request_id": "last_30_days",
                "bucket": "DAY",
                "since_datetime": format_time(
                    datetime_localtime - timedelta(days=30),  # noqa: WPS432
                ),
                "until_datetime": format_time(datetime_localtime),
                "operation": CONST_OPERATION,
                "units": units,
            },
        ]
        return {"queries": queries}
