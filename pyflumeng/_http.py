"""HTTP request headers shared by Flume authentication and API calls."""

import json
from dataclasses import dataclass
from typing import Mapping

from requests import Session

from ._version import __version__

USER_AGENT = f"PyFlumeNG/{__version__}"


def request_headers(
    session: Session, headers: Mapping[str, str | bytes] | None = None
) -> dict[str, str | bytes]:
    """Identify this client without mutating a caller-supplied HTTP session."""
    result = dict(headers or {})
    user_agent: str | bytes | None = session.headers.get("User-Agent")
    for key in tuple(result):
        if key.lower() == "user-agent":
            user_agent = result.pop(key)
    if isinstance(user_agent, bytes):
        result["User-Agent"] = USER_AGENT.encode("ascii") + b" " + user_agent
    elif user_agent:
        result["User-Agent"] = f"{USER_AGENT} {user_agent}"
    else:
        result["User-Agent"] = USER_AGENT
    return result


@dataclass(frozen=True)
class BufferedResponse:
    """Buffered aiohttp response for shared token and HTTP error parsing."""

    status_code: int
    headers: Mapping[str, str]
    content: bytes

    def json(self) -> object:
        return json.loads(self.content)
