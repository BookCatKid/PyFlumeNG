"""Authenticates to Flume API."""

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import RLock
from typing import (
    Callable,
    ClassVar,
    Dict,
    FrozenSet,
    Mapping,
    Optional,
    Tuple,
    TypedDict,
    TypeGuard,
)
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import jwt  # install pyjwt
from requests import RequestException, Response, Session

from ._http import BufferedResponse, request_headers
from ._token_file import token_file
from .constants import (  # noqa: WPS300
    DEFAULT_TIMEOUT,
    PORTAL_API_URL,
    PORTAL_CLIENT_ID,
    PORTAL_OAUTH_AUTHORIZE_URL,
    PORTAL_OAUTH_TOKEN_URL,
    PORTAL_REDIRECT_URI,
    URL_OAUTH_TOKEN,
)
from .errors import FlumeAuthError, FlumeRateLimitError, FlumeResponseError
from .rate_limit import RateLimitState  # noqa: WPS300
from .types import FlumeToken, JSONDict, ResourceId  # noqa: WPS300

LOGGER = logging.getLogger(__name__)


_OAUTH_CREDENTIAL_ERRORS = frozenset(
    {"invalid_client", "invalid_grant", "access_denied"}
)


class _InvalidGrant(FlumeAuthError):
    """The OAuth server rejected this grant specifically."""


def _check_auth_response(
    response: Response | BufferedResponse,
    rate_limit: RateLimitState,
    message: str,
    expected_statuses: Tuple[int, ...] = (200,),
) -> None:
    """Classify auth responses without including credential-bearing bodies."""
    rate_limit.update_from_headers(response.headers)
    status = response.status_code
    if status == 429:
        raise FlumeRateLimitError("Flume authentication rate limit exceeded", response)
    if status in expected_statuses:
        return
    if status in (401, 403):
        raise FlumeAuthError(message)
    if status == 400:
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            for field in ("error", "message"):
                error = body.get(field)
                if not isinstance(error, str):
                    continue
                code = error.lower().replace(" ", "_")
                if code == "invalid_grant":
                    raise _InvalidGrant(message)
                if code in _OAUTH_CREDENTIAL_ERRORS:
                    raise FlumeAuthError(message)
    raise FlumeResponseError("{0} (HTTP {1})".format(message, status))


def _validated_token(token: Mapping[str, object]) -> FlumeToken:
    """Validate required OAuth token fields while preserving extra fields."""
    fields = dict(token)
    if not _is_token(fields):
        raise FlumeResponseError(
            "Flume token response did not include an access token."
        )
    return fields


def _is_token(token: Mapping[str, object]) -> TypeGuard[FlumeToken]:
    access_token = token.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        return False
    if "refresh_token" in token and not isinstance(token["refresh_token"], str):
        raise FlumeResponseError("Invalid token field: refresh_token")
    return True


def _response_token(response: Response | BufferedResponse) -> FlumeToken:
    """Parse an OAuth response with predictable errors for invalid service output."""
    try:
        payload = response.json()
    except ValueError as exc:
        raise FlumeResponseError("Flume token response was not JSON.") from exc
    if not isinstance(payload, dict):
        raise FlumeResponseError("Flume token response was not an object.")
    tokens = payload.get("data")
    if not isinstance(tokens, list) or not tokens or not isinstance(tokens[0], Mapping):
        raise FlumeResponseError("Flume token response did not contain a token.")
    return _validated_token(tokens[0])


class _TokenClaims(TypedDict):
    user_id: ResourceId
    exp: float


def _token_claims(token: FlumeToken) -> _TokenClaims:
    """Decode the identity and expiration required for token management."""
    try:
        claims = jwt.decode(token["access_token"], options={"verify_signature": False})
        if not isinstance(claims.get("user_id"), (str, int)) or not isinstance(
            claims.get("exp"), (int, float)
        ):
            raise ValueError("Missing user ID or expiration")
        datetime.fromtimestamp(claims["exp"], tz=timezone.utc)
    except (
        jwt.exceptions.PyJWTError,
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        OSError,
    ) as exc:
        raise FlumeResponseError("Flume token has invalid JWT claims.") from exc
    return _TokenClaims(user_id=claims["user_id"], exp=claims["exp"])


class PersonalAuth:  # noqa: WPS214
    """Interact with API Authentication."""

    capabilities: ClassVar[FrozenSet[str]] = frozenset({"personal_api"})

    def __init__(  # noqa: WPS211
        self,
        username: str,
        password: str,
        client_id: str,
        client_secret: str,
        flume_token: Optional[Mapping[str, object]] = None,
        http_session: Optional[Session] = None,
        timeout: float = DEFAULT_TIMEOUT,
        on_token_change: Optional[Callable[[FlumeToken], None]] = None,
        recover_invalid_grant: bool = False,
        *,
        flume_token_file: str | Path | None = None,
    ) -> None:
        """

        Initialize the data object.

        Args:
            username: Username to authenticate.
            password: Password to authenticate.
            client_id: API client id.
            client_secret: API client secret.
            flume_token: Initial token supplied by the caller.
            flume_token_file: Optional JSON file managed by PersonalAuth.
            http_session: Requests Session()
            timeout: Requests timeout for throttling.
            on_token_change: Called with newly obtained Personal API tokens.
            recover_invalid_grant: Try one password login after a rejected refresh grant.

        """

        if flume_token_file is not None and (
            flume_token is not None or on_token_change is not None
        ):
            raise ValueError(
                "Use flume_token_file without flume_token or on_token_change"
            )
        self._file = (
            token_file(flume_token_file) if flume_token_file is not None else None
        )
        self._creds: Dict[str, str] = {
            "client_id": client_id,
            "client_secret": client_secret,
            "username": username,
            "password": password,
        }

        if http_session is None:
            self._http_session = Session()
        else:
            self._http_session = http_session

        self._timeout: float = timeout
        self._recover_invalid_grant = recover_invalid_grant
        self._on_token_change = on_token_change
        self._pending_token_change: Optional[FlumeToken] = None
        self._refresh_lock = self._file.lock if self._file else RLock()
        self._token: Optional[FlumeToken] = None
        self._decoded_token: Optional[_TokenClaims] = None
        self.user_id: Optional[ResourceId] = None
        self.authorization_header: Optional[Dict[str, str]] = None
        self.rate_limit: RateLimitState = RateLimitState(120)

        with self._refresh_lock:
            self._load_token(self._file.load() if self._file else flume_token)
            if self._file and self._token:
                self._file.latest = self._token.copy()
            self._verify_token()

    @property
    def token(self) -> Optional[FlumeToken]:
        """
            Return authorization token for session.

        Returns:
            Returns the current JWT token.

        """
        return self._token

    def save_token_file(self, path: str | Path) -> None:
        """Save a separately validated login once, without enabling automatic storage."""
        if self._file is not None:
            raise ValueError("Automatic token storage is already enabled")
        store = token_file(path)
        with self._refresh_lock, store.lock:
            assert self._token is not None
            store.replace(self._token)

    def _sync_file(self) -> bool:
        """Adopt a peer rotation and report whether the access token changed."""
        if self._file is None:
            return False
        self._file.flush()
        if self._file.latest is None or self._file.latest == self._token:
            return False
        previous = self._token
        self._load_token(self._file.latest, refresh_invalid=False)
        return (
            previous is None
            or previous["access_token"] != self._file.latest["access_token"]
        )

    def refresh_token(self) -> None:
        """Refresh authorization token for session."""
        with self._refresh_lock:
            if self._sync_file():
                self._verify_token()
                return
            self._notify_token_change()
            if self._token is None or not self._token.get("refresh_token"):
                self.retrieve_token()
                return
            payload = {
                "grant_type": "refresh_token",
                "refresh_token": self._token["refresh_token"],
                "client_id": self._creds["client_id"],
                "client_secret": self._creds["client_secret"],
            }

            self._receive_token(payload)

    def refresh(self) -> None:
        """Refresh through the common PyFlumeNG auth interface."""
        self.refresh_token()

    def ensure_valid(self) -> None:
        """Refresh when the personal token approaches expiry."""
        with self._refresh_lock:
            self._sync_file()
            self._notify_token_change()
            self._verify_token()

    def retrieve_token(self) -> None:
        """Authenticate using the configured Personal API credentials."""

        with self._refresh_lock:
            self._notify_token_change()
            payload = dict({"grant_type": "password"}, **self._creds)
            self._receive_token(payload)

    def _receive_token(self, payload: Mapping[str, str]) -> None:
        """Load and report a changed token obtained from the OAuth endpoint."""
        previous = self._token
        try:
            received = self._request_token(payload)
        except _InvalidGrant:
            if (
                not self._recover_invalid_grant
                or payload["grant_type"] != "refresh_token"
            ):
                raise
            self.retrieve_token()
            return
        try:
            self._load_token(received, refresh_invalid=False)
        except FlumeAuthError:
            raise
        except FlumeResponseError:
            if payload.get("grant_type") != "refresh_token":
                raise
            self.retrieve_token()
            return
        if self._token == received and self._token != previous:
            if self._file is not None:
                self._file.save(received)
            elif self._on_token_change is not None:
                self._pending_token_change = received.copy()
        self._notify_token_change()

    def _notify_token_change(self) -> None:
        """Retry a pending persistence callback until it succeeds."""
        pending = self._pending_token_change
        if pending is not None and self._on_token_change is not None:
            self._on_token_change(pending.copy())
            if self._pending_token_change == pending:
                self._pending_token_change = None

    def _load_token(
        self, token: Optional[Mapping[str, object]], *, refresh_invalid: bool = True
    ) -> None:
        """
        Update _token, decode token, user_id and auth header.

        Args:
            token: Authentication bearer token to be decoded.

        """
        if token is None:
            self.retrieve_token()
            return

        try:
            validated = _validated_token(token)
            decoded = _token_claims(validated)
        except FlumeResponseError:
            if not refresh_invalid:
                raise
            self.retrieve_token()
            return

        if self.user_id is not None and str(decoded["user_id"]) != str(self.user_id):
            raise FlumeAuthError("Replacement token belongs to a different account.")

        self._token = validated
        self._decoded_token = decoded
        self.user_id = decoded["user_id"]
        self.authorization_header = {
            "authorization": "Bearer {0}".format(validated["access_token"]),
        }

    def _request_token(self, payload: Mapping[str, str]) -> FlumeToken:
        """

        Request Authorization Payload.

        Args:
            payload: Request payload to get token request.

        Returns:
            Return response Authentication Bearer token from request.

        """

        headers = request_headers(
            self._http_session, {"content-type": "application/json"}
        )
        response = self._http_session.request(
            "POST",
            URL_OAUTH_TOKEN,
            json=payload,
            headers=headers,
            timeout=self._timeout,
        )

        LOGGER.debug("Personal token request returned HTTP %s", response.status_code)
        _check_auth_response(response, self.rate_limit, "Can't get personal token")

        return _response_token(response)

    def _verify_token(self) -> None:
        """Refresh when the token expires within two minutes."""
        if self._decoded_token is None:
            self.retrieve_token()
        if self._decoded_token is None:
            raise FlumeResponseError("Flume token could not be decoded.")
        token_expiration = datetime.fromtimestamp(
            self._decoded_token["exp"], tz=timezone.utc
        )
        time_difference = datetime.now(timezone.utc) + timedelta(minutes=2)
        LOGGER.debug("Token expiration time: %s", token_expiration)  # noqa: WPS323
        LOGGER.debug("Token comparison time: %s", time_difference)  # noqa: WPS323

        if token_expiration <= time_difference:
            self.refresh_token()


def _portal_code(location: str | None, state: str) -> str:
    params = parse_qs(urlparse(location or "").query)
    code = params.get("code", [None])[0]
    returned_state = params.get("state", [None])[0]
    error = params.get("error", [None])[0]
    if returned_state != state:
        raise FlumeResponseError("Portal authorization returned an invalid state.")
    if error in _OAUTH_CREDENTIAL_ERRORS:
        raise FlumeAuthError("Portal authorization rejected credentials.")
    if error:
        raise FlumeResponseError("Portal authorization failed.")
    if code is None:
        raise FlumeResponseError(
            "Portal authorization did not return a valid code.",
        )
    return code


class PortalAuth:  # noqa: WPS214
    """Authenticate using the customer portal OAuth authorization-code flow.

    The Personal API password grant produces a token with ``update:personal``
    scope, but usage-alert rule writes require the portal's ``customer-portal``
    client and its broader ``update`` scope.
    """

    capabilities: ClassVar[FrozenSet[str]] = frozenset(
        {"personal_api", "portal_api", "portal_writes"}
    )

    def __init__(
        self,
        username: str,
        password: str,
        flume_token: Optional[Mapping[str, object]] = None,
        http_session: Optional[Session] = None,
        timeout: float = DEFAULT_TIMEOUT,
        on_token_change: Optional[Callable[[FlumeToken], None]] = None,
        *,
        recover_invalid_grant: bool = False,
    ) -> None:
        """Optionally repeat portal login once when a refresh grant is rejected."""
        self._recover_invalid_grant = recover_invalid_grant
        self._username: str = username
        self._password: str = password
        self._timeout: float = timeout
        self._refresh_lock = RLock()
        self._on_token_change = on_token_change
        self._pending_token_change: Optional[FlumeToken] = None
        self._http_session: Session = http_session or Session()
        self._token: Optional[FlumeToken] = None
        self._decoded_token: Optional[_TokenClaims] = None
        self.user_id: Optional[ResourceId] = None
        self.authorization_header: Optional[Dict[str, str]] = None
        self.rate_limit: RateLimitState = RateLimitState(72000)

        if flume_token is None:
            self.retrieve_token()
        else:
            self._load_token(flume_token)
        self._verify_token()

    @property
    def token(self) -> Optional[FlumeToken]:
        """Return the current portal token response."""
        return self._token

    def retrieve_token(self) -> None:
        """Authenticate through the portal and exchange the authorization code."""
        with self._refresh_lock:
            self._notify_token_change()
            state = uuid4().hex
            response = self._http_session.get(
                PORTAL_API_URL + "/account/login",
                params={
                    "client_id": PORTAL_CLIENT_ID,
                    "redirect_uri": PORTAL_REDIRECT_URI,
                    "state": state,
                    "response_type": "code",
                },
                headers=request_headers(self._http_session),
                timeout=self._timeout,
            )
            _check_auth_response(response, self.rate_limit, "Can't open portal login")
            response = self._http_session.post(
                PORTAL_OAUTH_AUTHORIZE_URL,
                data={
                    "username": self._username,
                    "password": self._password,
                    "response_type": "code",
                    "client_id": PORTAL_CLIENT_ID,
                    "redirect_uri": PORTAL_REDIRECT_URI,
                    "state": state,
                },
                allow_redirects=False,
                headers=request_headers(self._http_session),
                timeout=self._timeout,
            )

            _check_auth_response(
                response,
                self.rate_limit,
                "Can't authorize portal user",
                (301, 302, 303, 307, 308),
            )

            location = response.headers.get("Location")
            code = _portal_code(location, state)

            self._accept_token(
                self._request_portal_token(
                    {
                        "client_id": PORTAL_CLIENT_ID,
                        "code": code,
                        "grant_type": "authorization_code",
                        "redirect_uri": PORTAL_REDIRECT_URI,
                    }
                )
            )
            self._notify_token_change()

    def refresh_token(self) -> None:
        """Refresh the portal token using its form-encoded refresh flow."""
        with self._refresh_lock:
            self._notify_token_change()
            if self._token is None:
                raise FlumeResponseError("Flume portal session is not authenticated.")
            refresh_token = self._token.get("refresh_token")
            if not refresh_token:
                self.retrieve_token()
                return
            try:
                self._rotate_token(refresh_token)
            except _InvalidGrant:
                if not self._recover_invalid_grant:
                    raise
                self.retrieve_token()
                return
            self._notify_token_change()

    def _rotate_token(self, refresh_token: str) -> str:
        """Queue the new credentials until the caller persists or revokes them."""
        response = self._http_session.post(
            PORTAL_OAUTH_TOKEN_URL,
            data=(
                "grant_type=refresh_token&client_id={0}&refresh_token={1}".format(
                    PORTAL_CLIENT_ID, refresh_token
                )
            ),
            headers=request_headers(
                self._http_session,
                {"Content-Type": "application/x-www-form-urlencoded"},
            ),
            timeout=self._timeout,
        )
        _check_auth_response(response, self.rate_limit, "Can't refresh portal token")
        token = _response_token(response)
        rotated = token.setdefault("refresh_token", refresh_token)
        self._accept_token(token)
        return rotated

    def refresh(self) -> None:
        """Refresh through the common PyFlumeNG auth interface."""
        self.refresh_token()

    def ensure_valid(self) -> None:
        """Refresh when the portal token approaches expiry."""
        with self._refresh_lock:
            self._notify_token_change()
            self._verify_token()

    def _accept_token(self, token: FlumeToken) -> None:
        previous = self._token
        self._load_token(token)
        if self._token != previous and self._on_token_change is not None:
            self._pending_token_change = token.copy()

    def _notify_token_change(self) -> None:
        pending = self._pending_token_change
        if pending is not None and self._on_token_change is not None:
            self._on_token_change(pending.copy())
            if self._pending_token_change == pending:
                self._pending_token_change = None

    def logout(self) -> JSONDict:
        """Revoke any portal refresh token and clear local authentication state."""
        with self._refresh_lock:
            refresh_token = self._token.get("refresh_token") if self._token else None
            if refresh_token:
                if self._needs_refresh():
                    refresh_token = self._rotate_token(refresh_token)
                try:
                    response = self._http_session.post(
                        PORTAL_API_URL + "/oauth/logout",
                        json={"refresh_token": refresh_token},
                        headers=request_headers(
                            self._http_session, self.authorization_header
                        ),
                        timeout=self._timeout,
                    )
                    _check_auth_response(
                        response, self.rate_limit, "Can't log out of portal"
                    )
                except (RequestException, FlumeResponseError):
                    # A previous attempt may still have a token waiting to be saved.
                    self._notify_token_change()
                    raise
                try:
                    result = response.json()
                except ValueError:
                    result = {}
            else:
                result = {}
            self._token = None
            self._decoded_token = None
            self.user_id = None
            self.authorization_header = None
            self._pending_token_change = None
            return result if isinstance(result, dict) else {}

    def _load_token(self, token: Mapping[str, object]) -> None:
        """Update token, user ID, decoded claims, and authorization header."""
        validated = _validated_token(token)
        decoded_token = _token_claims(validated)
        self._token = validated
        self._decoded_token = decoded_token
        self.user_id = decoded_token["user_id"]
        self.authorization_header = {
            "authorization": "Bearer {0}".format(validated["access_token"]),
        }

    def _request_portal_token(self, payload: JSONDict) -> FlumeToken:
        """Exchange a portal authorization code for an access token."""
        response = self._http_session.post(
            PORTAL_OAUTH_TOKEN_URL,
            json=payload,
            headers=request_headers(
                self._http_session, {"Content-Type": "application/json"}
            ),
            timeout=self._timeout,
        )
        _check_auth_response(response, self.rate_limit, "Can't get portal token")
        return _response_token(response)

    def _verify_token(self) -> None:
        """Refresh five minutes before expiry, matching the customer portal."""
        if self._needs_refresh():
            self.refresh_token()

    def _needs_refresh(self) -> bool:
        if self._decoded_token is None:
            raise FlumeResponseError("Flume portal session is not authenticated.")
        token_expiration = datetime.fromtimestamp(
            self._decoded_token["exp"], tz=timezone.utc
        )
        time_difference = datetime.now(timezone.utc) + timedelta(minutes=5)
        return token_expiration <= time_difference
