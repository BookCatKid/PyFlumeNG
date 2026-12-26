"""Exercise the async clients over real loopback HTTP with synthetic credentials."""

import asyncio
import inspect
import json
import time
from urllib.parse import urlencode

import jwt
import pytest
import pytest_asyncio
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from pyflumeng import (
    AsyncFlumeClient,
    AsyncPersonalAuth,
    AsyncPortalAuth,
    Device,
    FlumeAuthError,
    FlumeCapabilityError,
    FlumeClient,
    FlumeHTTPError,
    FlumeRateLimitError,
    FlumeResponseError,
    FlumeUnauthorizedError,
    _async_transport,
    async_auth,
)
from pyflumeng._version import __version__

CREDS = ("user", "password", "client", "secret")


def pair(label, lifetime=14400, uid=123):
    return {
        "refresh_token": label,
        "access_token": jwt.encode(
            {"user_id": uid, "label": label, "exp": int(time.time()) + lifetime},
            "a" * 32,
        ),
    }


@pytest_asyncio.fixture
async def api(monkeypatch):
    routes = {}

    async def dispatch(request):
        return await routes[request.path](request)

    app = web.Application()
    app.router.add_route("*", "/{path:.*}", dispatch)
    async with TestServer(app) as server:
        base = str(server.make_url("/")).rstrip("/")
        for module in (async_auth, _async_transport):
            monkeypatch.setattr(module, "PORTAL_API_URL", base)
        monkeypatch.setattr(_async_transport, "API_BASE_URL", base)
        monkeypatch.setattr(async_auth, "URL_OAUTH_TOKEN", base + "/oauth/token")
        monkeypatch.setattr(async_auth, "PORTAL_OAUTH_TOKEN_URL", base + "/oauth/token")
        monkeypatch.setattr(
            async_auth, "PORTAL_OAUTH_AUTHORIZE_URL", base + "/oauth/authorize"
        )
        yield routes


def test_endpoint_parity():
    for name, method in inspect.getmembers(FlumeClient, inspect.isfunction):
        if name.startswith("_"):
            continue
        alternate = getattr(AsyncFlumeClient, name)
        assert (
            inspect.signature(method).parameters.keys()
            == inspect.signature(alternate).parameters.keys()
        )
        if name == "iter_pages":
            assert inspect.isasyncgenfunction(alternate)
        elif name != "build_notification_usage_query":
            assert inspect.iscoroutinefunction(alternate)


@pytest.mark.asyncio
async def test_personal_pagination(api):
    grants, pages = [], []
    token = pair("login")

    async def login(request):
        grants.append(await request.json())
        return web.json_response({"data": [token]})

    async def devices(request):
        assert request.headers["Authorization"] == "Bearer " + token["access_token"]
        assert request.headers["User-Agent"] == f"PyFlumeNG/{__version__} Example"
        pages.append(dict(request.query))
        offset = int(request.query["offset"])
        return web.json_response(
            {
                "data": [{"id": offset}],
                "pagination": {
                    "next": "/users/123/devices?offset=1" if not offset else None
                },
            }
        )

    api["/oauth/token"] = login
    api["/users/123/devices"] = devices
    async with ClientSession(headers={"User-Agent": "Example"}) as session:
        auth = AsyncPersonalAuth(*CREDS, http_session=session)
        async with AsyncFlumeClient(auth) as client:
            assert auth.token is None
            result = await client.list_devices(user=False)
            assert all(isinstance(item, Device) for item in result)
            assert [item.id for item in result] == [0, 1]
            assert pages == [
                {"user": "false", "location": "true", "limit": "2000", "offset": str(i)}
                for i in range(2)
            ]
            assert grants == [
                {
                    "grant_type": "password",
                    "username": "user",
                    "password": "password",
                    "client_id": "client",
                    "client_secret": "secret",
                }
            ]
        assert not session.closed


@pytest.mark.asyncio
async def test_notification_limit(api):
    """Follow sparse pages until the requested number of results is reached."""
    path = "/users/123/notifications"
    offsets = []

    async def notifications(request):
        offsets.append(request.query["offset"])
        if len(offsets) == 2:
            return web.json_response({"data": [{"id": 2}, {"id": 3}]})
        return web.json_response(
            {
                "data": [{"id": 1}],
                "pagination": {"next": path + "?offset=60"},
            }
        )

    api[path] = notifications
    auth = AsyncPersonalAuth(*CREDS, flume_token=pair("old"))
    async with AsyncFlumeClient(auth) as client:
        items = await client.list_notifications(read=None, offset=10, limit=2)
        assert [item.id for item in items] == [1, 2]
        assert offsets == ["10", "60"]


@pytest.mark.asyncio
async def test_simultaneous_401(api):
    old, new = pair("old"), pair("new")
    blocked = asyncio.Event()
    grants, requests = [], []

    async def renew(request):
        grants.append(await request.json())
        return web.json_response({"data": [new]})

    async def endpoint(request):
        header = request.headers["Authorization"]
        requests.append(header)
        if header == "Bearer " + old["access_token"]:
            if len(requests) == 2:
                blocked.set()
            await asyncio.wait_for(blocked.wait(), 3)
            return web.Response(status=401)
        return web.json_response({"data": [{"id": 1}]})

    api["/oauth/token"] = renew
    api["/users/123/devices"] = api["/users/123/notifications"] = endpoint
    auth = AsyncPersonalAuth(*CREDS, flume_token=old)
    async with AsyncFlumeClient(auth) as client:
        devices, notes = await asyncio.gather(
            client.list_devices(), client.list_notifications(read=None)
        )
        assert devices[0].id == notes[0].id == 1
        assert len(grants) == 1
        assert grants[0]["refresh_token"] == "old"
        assert requests.count("Bearer " + new["access_token"]) == 2
        session = auth.session
    assert session.closed


@pytest.mark.asyncio
async def test_cancel_rotation_during_reload(api, tmp_path):
    path = tmp_path / "token"
    path.write_text(json.dumps(pair("old", 60)))
    new = pair("new")
    started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def rotate(request):
        calls.append(await request.json())
        started.set()
        await asyncio.wait_for(release.wait(), 3)
        return web.json_response({"data": [new]})

    api["/oauth/token"] = rotate
    async with AsyncPersonalAuth(
        *CREDS, flume_token_file=path
    ) as first, AsyncPersonalAuth(*CREDS, flume_token_file=str(path)) as other:
        task = asyncio.create_task(first.ensure_valid())
        await asyncio.wait_for(started.wait(), 3)
        task.cancel()
        reload = asyncio.create_task(other.ensure_valid())
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        await reload
        assert json.loads(path.read_bytes()) == other.token == new
        assert len(calls) == 1


@pytest.mark.asyncio
async def test_portal_login_write_and_logout(api):
    token = pair("portal")
    events = []

    async def login(request):
        events.append(request.query["state"])
        return web.Response(text="login")

    async def authorize(request):
        data = await request.post()
        assert data["state"] == events[0]
        return web.Response(
            status=302,
            headers={
                "Location": "https://portal.flumewater.com/?"
                + urlencode({"code": "approved", "state": events[0]})
            },
        )

    async def exchange(request):
        assert (await request.json())["code"] == "approved"
        return web.json_response({"data": [token]})

    async def write(request):
        assert request.method == "POST"
        assert await request.json() == {"name": "Home"}
        return web.json_response({"data": {"id": 2}})

    async def logout(request):
        assert await request.json() == {"refresh_token": "portal"}
        return web.json_response({"success": True})

    api.update(
        {
            "/account/login": login,
            "/oauth/authorize": authorize,
            "/oauth/token": exchange,
            "/users/123/locations": write,
            "/oauth/logout": logout,
        }
    )
    auth = AsyncPortalAuth("user", "password")
    async with AsyncFlumeClient(auth) as client:
        assert await client.create_location({"name": "Home"}) == {"id": 2}
        assert await auth.logout() == {"success": True}
        assert auth.token is None
        with pytest.raises(FlumeAuthError):
            await client.list_devices()


@pytest.mark.asyncio
async def test_portal_refresh_logout_retry(api):
    refreshed = pair("r+&=")
    saved = []

    async def save(token):
        saved.append(token)

    async def refresh(request):
        assert (await request.post())["refresh_token"] == "old+&="
        return web.json_response({"data": [refreshed]})

    async def fail(request):
        return web.Response(status=503)

    api.update({"/oauth/token": refresh, "/oauth/logout": fail})
    async with AsyncPortalAuth(
        "user", "password", flume_token=pair("old+&=", 180), on_token_change=save
    ) as auth:
        with pytest.raises(FlumeResponseError):
            await auth.logout()
        assert saved == [refreshed]


@pytest.mark.asyncio
async def test_invalid_grant_and_callback_retry(api):
    new = pair("new")
    attempts, grants = [], []

    async def save(token):
        attempts.append(token)
        if len(attempts) == 1:
            raise OSError

    async def exchange(request):
        grants.append((await request.json())["grant_type"])
        if grants[-1] == "refresh_token":
            return web.json_response({"error": "invalid_grant"}, status=400)
        return web.json_response({"data": [new]})

    api["/oauth/token"] = exchange
    async with AsyncPersonalAuth(
        *CREDS,
        flume_token=pair("old", 60),
        on_token_change=save,
        recover_invalid_grant=True,
    ) as auth:
        with pytest.raises(OSError):
            await auth.ensure_valid()
        await auth.ensure_valid()
        assert grants == ["refresh_token", "password"]
        assert attempts == [new, new]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "error"),
    [(401, FlumeUnauthorizedError), (429, FlumeRateLimitError), (500, FlumeHTTPError)],
)
async def test_http_errors(api, status, error):
    async def reject(request):
        return web.json_response(
            {"message": "retry"}, status=status, headers={"Retry-After": "50"}
        )

    async def renew(request):
        return web.json_response({"data": [pair("new")]})

    api.update({"/test": reject, "/oauth/token": renew})
    async with AsyncFlumeClient(
        AsyncPersonalAuth(*CREDS, flume_token=pair("initial"))
    ) as client:
        with pytest.raises(error) as caught:
            await client.request("GET", "/test")
        assert caught.value.status_code == status
        assert caught.value.envelope == {"message": "retry"}
        if status == 429:
            assert caught.value.retry_after_seconds == 50


@pytest.mark.asyncio
async def test_query_batches_and_raw_response(api):
    sizes = []

    async def query(request):
        batch = (await request.json())["queries"]
        sizes.append(len(batch))
        return web.json_response({"data": [{item["request_id"]: [] for item in batch}]})

    async def raw(request):
        return web.json_response({"data": []})

    api.update({"/users/123/devices/99/query": query, "/raw": raw})
    async with AsyncFlumeClient(
        AsyncPersonalAuth(*CREDS, flume_token=pair("valid"))
    ) as client:
        result = await client.query(
            99, {"queries": [{"request_id": str(i)} for i in range(21)]}
        )
        assert len(result[0].to_dict()) == 21
        assert sizes == [10, 10, 1]
        assert await (await client.raw_response("GET", "/raw")).json() == {"data": []}
        with pytest.raises(FlumeCapabilityError):
            await client.create_location({})
        with pytest.raises(FlumeResponseError, match="origin"):
            await client.request("GET", "https://example.invalid/")


@pytest.mark.asyncio
async def test_usage_summary_with_timezone_lookup(api):
    async def devices(request):
        return web.json_response(
            {"data": [{"id": 99, "type": 2, "location": {"tz": "UTC"}}]}
        )

    async def usage(request):
        queries = (await request.json())["queries"]
        return web.json_response(
            {"data": [{q["request_id"]: [{"value": 2.5}] for q in queries}]}
        )

    api["/users/123/devices"] = devices
    api["/users/123/devices/99/query"] = usage
    async with AsyncFlumeClient(
        AsyncPersonalAuth(*CREDS, flume_token=pair("cached"))
    ) as client:
        result = await client.get_usage_summary(99)
        assert result.current_interval == 2.5
        assert result.last_60_min == 2.5


@pytest.mark.asyncio
async def test_reauthentication_replaces_cached_pair(tmp_path):
    old, new = pair("old"), pair("new")
    path = tmp_path / "token"
    path.write_text(json.dumps(old))
    async with AsyncPersonalAuth(
        *CREDS, flume_token_file=path
    ) as active, AsyncPersonalAuth(*CREDS, flume_token=new) as validated:
        await active.ensure_valid()
        assert active.token == old
        await validated.save_token_file(path)
        await active.ensure_valid()
        assert active.token == new == json.loads(path.read_bytes())


@pytest.mark.asyncio
async def test_non_replayable_upload(api):
    sent = []

    async def stream():
        yield b"hello"

    async def upload(request):
        sent.append(await request.read())
        return web.Response(status=401)

    async def refresh(request):
        return web.json_response({"data": [pair("new")]})

    api.update({"/upload": upload, "/oauth/token": refresh})
    async with AsyncFlumeClient(
        AsyncPersonalAuth(*CREDS, flume_token=pair("old"))
    ) as client:
        with pytest.raises(FlumeHTTPError, match="Cannot replay"):
            await client.request("POST", "/upload", data=stream())
        assert sent == [b"hello"]


@pytest.mark.asyncio
@pytest.mark.parametrize("sync_before_reply", [True, False])
async def test_401_with_peer_refresh_only(api, tmp_path, sync_before_reply):
    old, new = pair("old"), pair("new")
    path = tmp_path / "token"
    path.write_text(json.dumps(old))
    auth = AsyncPersonalAuth(*CREDS, flume_token_file=path)
    grants, headers = [], []

    async def renew(request):
        grants.append(await request.json())
        return web.json_response({"data": [new]})

    async def devices(request):
        headers.append(request.headers["Authorization"])
        if len(headers) == 1:
            async with AsyncPersonalAuth(
                *CREDS, flume_token=dict(old, refresh_token="peer")
            ) as peer:
                await peer.save_token_file(path)
            if sync_before_reply:
                await auth.ensure_valid()
            return web.Response(status=401)
        return web.json_response({"data": [{"id": 1}]})

    api["/oauth/token"] = renew
    api["/users/123/devices"] = devices
    async with AsyncFlumeClient(auth) as client:
        await client.list_devices()
    assert [grant["refresh_token"] for grant in grants] == ["peer"]
    assert headers == ["Bearer " + token["access_token"] for token in (old, new)]


@pytest.mark.asyncio
async def test_cancel_save_during_refresh(api, tmp_path):
    path = tmp_path / "token"
    new = pair("new")
    started, release = asyncio.Event(), asyncio.Event()

    async def rotate(request):
        started.set()
        await release.wait()
        return web.json_response({"data": [new]})

    api["/oauth/token"] = rotate
    async with AsyncPersonalAuth(*CREDS, flume_token=pair("old", 60)) as auth:
        task = asyncio.create_task(auth.save_token_file(path))
        await asyncio.wait_for(started.wait(), 3)
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert json.loads(path.read_bytes()) == new


@pytest.mark.asyncio
async def test_cancel_reports_failed_persistence(api):
    new = pair("new")
    started, release = asyncio.Event(), asyncio.Event()
    attempts = []

    async def rotate(request):
        return web.json_response({"data": [new]})

    async def save(token):
        attempts.append(token)
        if len(attempts) == 1:
            started.set()
            await release.wait()
            raise OSError("write failed")

    api["/oauth/token"] = rotate
    async with AsyncPersonalAuth(
        *CREDS, flume_token=pair("old", 60), on_token_change=save
    ) as auth:
        task = asyncio.create_task(auth.ensure_valid())
        await asyncio.wait_for(started.wait(), 3)
        task.cancel()
        release.set()
        with pytest.raises(OSError, match="write failed"):
            await task
        await auth.ensure_valid()
        assert attempts == [new, new]


@pytest.mark.asyncio
async def test_shared_refresh_retry_after(api, monkeypatch):
    """A queued poll must observe the first refresh's retry deadline."""
    now = 1000.0
    monkeypatch.setattr(async_auth, "monotonic", lambda: now)
    grants = []

    async def renew(request):
        grants.append((await request.json())["grant_type"])
        if len(grants) == 1:
            return web.Response(status=429, headers={"Retry-After": "120"})
        return web.json_response({"data": [pair("new")]})

    async def empty(request):
        return web.json_response({"data": []})

    api["/oauth/token"] = renew
    api["/users/123/notifications"] = api["/users/123/devices/1/query"] = empty
    auth = AsyncPersonalAuth(*CREDS, flume_token=pair("old", 60))
    async with AsyncFlumeClient(auth) as client:
        results = await asyncio.gather(
            client.get_usage_summary(1, "UTC"),
            client.list_notifications(),
            return_exceptions=True,
        )
        assert grants == ["refresh_token"]
        for error in results:
            assert isinstance(error, FlumeRateLimitError)
            assert error.retry_after_seconds == 120

        now += 119
        with pytest.raises(FlumeRateLimitError) as caught:
            await client.list_notifications()
        assert caught.value.retry_after_seconds == 1
        assert grants == ["refresh_token"]

        now += 1
        assert await client.list_notifications() == []
        assert grants == ["refresh_token", "refresh_token"]
