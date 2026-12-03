"""All functions to support Flume App."""

import logging
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from requests import Response

from .constants import API_BASE_URL, PORTAL_API_URL
from .errors import FlumeResponseError as FlumeResponseError


def api_base_url(flume_auth: Any) -> str:
    """Return the API host appropriate for the auth token in use."""
    capabilities: Any = getattr(flume_auth, "capabilities", frozenset())
    return PORTAL_API_URL if "portal_api" in capabilities else API_BASE_URL


def api_url(flume_auth: Any, path: str) -> str:
    """Build an auth-aware API URL from a relative or paginated path."""
    parsed = urlsplit(path)
    normalized = parsed.path
    if parsed.query:
        normalized += "?" + parsed.query
    return api_base_url(flume_auth).rstrip("/") + "/" + normalized.lstrip("/")


def configure_logger(name: str) -> logging.Logger:
    """Configure and return a custom logger for the given name.

    Args:
        name (string): Name of logger

    Returns:
        object: Logger Handler
    """
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)

    logger_handler = logging.StreamHandler()
    formatter = logging.Formatter(
        "{asctime} - {name} - {levelname} - {message}",
        style="{",
    )
    logger_handler.setFormatter(formatter)

    logger.addHandler(logger_handler)

    return logger


def format_time(time: datetime) -> str:
    """
    Format time based on strftime.

    Args:
        time: Expected time as datetime.datetime class

    Returns:
        Formatted time.

    """
    return time.replace(second=0).strftime("%Y-%m-%d %H:%M:%S")  # noqa: WPS323


def format_start_today(time: datetime) -> str:
    """
    Format time starting at 00:00:00 provided datetime.

    Args:
        time: Expected time as datetime.datetime class

    Returns:
        Formatted time.

    """
    return format_time(datetime.combine(time, datetime.min.time()))


def format_start_month(time: datetime) -> str:
    """
    Format time starting at the first of the month for provided datetime.

    Args:
        time: Expected time as datetime.datetime class

    Returns:
        Formatted time.

    """
    return format_time(
        datetime.combine(
            time.replace(day=1),
            datetime.min.time(),
        ),
    )


def format_start_week(time: datetime) -> str:
    """
    Format time starting at the start of week for provided datetime.

    Args:
        time: Expected time as datetime.datetime class

    Returns:
        Formatted time.

    """
    return format_time(
        datetime.combine(
            time - timedelta(days=time.weekday()),
            datetime.min.time(),
        ),
    )


def flume_response_error(message: str, response: Response) -> None:
    """Define a function to handle response errors from the Flume API.

    Args:
        message (string): Message received as error
        response (string): Response received as error

    Raises:
        FlumeResponseError: Exception raised when the status code is not 200.
    """
    if response.status_code == 200:
        return

    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    detailed = body.get("detailed")
    if isinstance(detailed, list):
        detailed = next((item for item in detailed if item), None)
    if response.status_code == 400:
        error_message = detailed or body.get("message")
    else:
        error_message = body.get("message") or detailed
    error_message = error_message or response.reason or "Unknown error"

    raise FlumeResponseError(
        "Message:{0}.\nResponse code returned:{1}.\nError message returned:{2}.".format(
            message,
            response.status_code,
            error_message,
        ),
    )
