"""Shared public typing aliases for PyFlumeNG."""

from typing import Dict, List, Mapping, TypedDict, Union

JSONPrimitive = Union[None, bool, int, float, str]
JSONValue = Union[JSONPrimitive, List["JSONValue"], Dict[str, "JSONValue"]]
JSONDict = Dict[str, JSONValue]
JSONList = List[JSONValue]
ResourceId = Union[int, str]
RequestParams = Mapping[str, JSONValue]


class _RequiredFlumeToken(TypedDict):
    """Fields every successful Flume OAuth token response must contain."""

    access_token: str


class FlumeToken(_RequiredFlumeToken, total=False):
    """OAuth token fields returned by Flume's Personal and Portal flows."""

    refresh_token: str
    token_type: str
    scope: str
    expires_in: int
