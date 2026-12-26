"""Exceptions raised by PyFlumeNG."""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Optional

from requests import Response

from ._http import BufferedResponse
from .types import JSONDict, JSONValue


class FlumeError(Exception):
    """Base exception for PyFlumeNG."""


class FlumeResponseError(FlumeError):
    """Raised when Flume returns invalid or unsuccessful response data."""


class FlumeAuthError(FlumeResponseError):
    """Raised when the server rejects authentication credentials."""


class FlumeCapabilityError(FlumeError):
    """Raised when an auth flow lacks a required API capability."""


class FlumeHTTPError(FlumeResponseError):
    """Raised for a non-successful Flume API response."""

    def __init__(
        self,
        message: str,
        response: Optional[Response | BufferedResponse] = None,
        envelope: Optional[JSONDict] = None,
    ) -> None:
        self.message: str = message
        self.response: Optional[Response | BufferedResponse] = response
        self.envelope: JSONDict = envelope or {}
        self.status_code: Optional[int] = getattr(response, "status_code", None)
        code = self.envelope.get("code")
        self.code: Optional[int] = code if isinstance(code, int) else None
        self.detailed: Optional[JSONValue] = self.envelope.get("detailed")
        detail = self.envelope.get("message") or self.detailed or message
        super().__init__(
            "{0} (HTTP {1}, Flume code {2}): {3}".format(
                message,
                self.status_code,
                self.code,
                detail,
            ),
        )


class FlumeUnauthorizedError(FlumeHTTPError, FlumeAuthError):
    """Raised when a request is still unauthorized after refreshing."""


class FlumeRateLimitError(FlumeHTTPError):
    """Raised when Flume rejects a request because of rate limiting."""

    @property
    def retry_after(self) -> Optional[str]:
        """Return the server Retry-After value, when provided."""
        if self.response is None:
            return None
        return self.response.headers.get("Retry-After")

    @property
    def retry_after_seconds(self) -> Optional[float]:
        """Return a positive delay for either HTTP Retry-After format."""
        value = self.retry_after
        if not value:
            return None
        try:
            if value.isascii() and value.isdecimal():
                delay = float(int(value))
            else:
                deadline = parsedate_to_datetime(value)
                if deadline.tzinfo is None:
                    deadline = deadline.replace(tzinfo=timezone.utc)
                delay = (deadline - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return None
        return delay if delay > 0 else None
