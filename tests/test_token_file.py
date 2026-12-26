"""Personal API token file compatibility and rotation."""

import gc
import json
import os
import stat
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Event

import jwt
import pytest

from pyflumeng import FlumeClient, PersonalAuth
from pyflumeng.constants import API_BASE_URL, URL_OAUTH_TOKEN
from pyflumeng.errors import FlumeAuthError, FlumeResponseError

from .constants import CONST_FLUME_TOKEN

CREDS = ("user", "password", "client", "secret")
TOKEN = dict(CONST_FLUME_TOKEN)
NEW = dict(
    TOKEN,
    access_token=jwt.encode({"user_id": "user_id", "exp": 29999999997}, "z" * 32),
    refresh_token="replacement",
    extra={"preserved": True},
)


def read(path):
    return json.loads(path.read_bytes())


def test_default_in_memory(tmp_path, monkeypatch, requests_mock):
    monkeypatch.chdir(tmp_path)
    requests_mock.post(URL_OAUTH_TOKEN, json={"data": [TOKEN]})
    assert PersonalAuth(*CREDS).token == TOKEN
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("kwargs", [{"flume_token": TOKEN}, {"on_token_change": print}])
def test_conflicting_storage(tmp_path, kwargs):
    with pytest.raises(ValueError, match="flume_token_file"):
        PersonalAuth(*CREDS, flume_token_file=tmp_path / "token", **kwargs)


def test_legacy_file(tmp_path, requests_mock):
    path = tmp_path / "FLUME_TOKEN_FILE-user"
    path.write_text(json.dumps(TOKEN, indent=2))
    before = path.read_bytes()
    auth = PersonalAuth(*CREDS, flume_token_file=str(path))
    auth.ensure_valid()
    assert auth.token == TOKEN
    assert not requests_mock.called
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "contents", [b"{", b"[]", b"{}", b"\xff", b'{"access_token":"bad"}']
)
def test_invalid_cache(tmp_path, requests_mock, contents):
    path = tmp_path / "token"
    path.write_bytes(contents)
    login = requests_mock.post(URL_OAUTH_TOKEN, json={"data": [NEW]})
    auth = PersonalAuth(*CREDS, flume_token_file=path)
    assert login.call_count == 1
    assert login.last_request.json()["grant_type"] == "password"
    assert read(path) == auth.token == NEW
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_unreadable_cache(tmp_path, requests_mock):
    with pytest.raises(OSError):
        PersonalAuth(*CREDS, flume_token_file=tmp_path)
    assert not requests_mock.called


def test_rotation_during_startup(tmp_path, requests_mock):
    path = tmp_path / "token"
    expired = jwt.encode(
        {"user_id": "user_id", "exp": int(datetime.now(timezone.utc).timestamp()) + 30},
        "x" * 32,
    )
    path.write_text(json.dumps(dict(TOKEN, access_token=expired)))
    refresh = requests_mock.post(URL_OAUTH_TOKEN, json={"data": [NEW]})
    auth = PersonalAuth(*CREDS, flume_token_file=path)
    assert refresh.last_request.json()["refresh_token"] == TOKEN["refresh_token"]
    assert read(path) == auth.token == NEW
    assert PersonalAuth(*CREDS, flume_token_file=path).token == NEW
    assert refresh.call_count == 1


def test_failed_startup_write_survives_collection(tmp_path, monkeypatch, requests_mock):
    path = tmp_path / "token"
    expired = jwt.encode({"user_id": "user_id", "exp": 1}, "x" * 32)
    path.write_text(json.dumps(dict(TOKEN, access_token=expired)))
    refresh = requests_mock.post(URL_OAUTH_TOKEN, json={"data": [NEW]})

    def fail(*args):
        raise PermissionError

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail)
        with pytest.raises(PermissionError):
            PersonalAuth(*CREDS, flume_token_file=path)
    gc.collect()
    assert PersonalAuth(*CREDS, flume_token_file=path).token == read(path) == NEW
    assert refresh.call_count == 1


def test_symlink_shares_rotation(tmp_path, requests_mock):
    path = tmp_path / "token"
    path.write_text(json.dumps(TOKEN))
    link = tmp_path / "alias"
    link.symlink_to(path.name)
    original = PersonalAuth(*CREDS, flume_token_file=path)
    alias = PersonalAuth(*CREDS, flume_token_file=link)
    refresh = requests_mock.post(URL_OAUTH_TOKEN, json={"data": [NEW]})
    alias.refresh_token()
    original.refresh_token()
    assert link.is_symlink()
    assert original.token == read(path) == NEW
    assert refresh.call_count == 1


@pytest.mark.parametrize("sync_before_reply", [True, False])
def test_401_after_peer_updates_only_refresh_token(
    tmp_path, requests_mock, sync_before_reply
):
    path = tmp_path / "token"
    path.write_text(json.dumps(TOKEN))
    auth = PersonalAuth(*CREDS, flume_token_file=path)
    peer = PersonalAuth(*CREDS, flume_token=dict(TOKEN, refresh_token="peer"))

    def reject(request, context):
        peer.save_token_file(path)
        if sync_before_reply:
            auth.ensure_valid()
        context.status_code = 401
        return {}

    endpoint = requests_mock.get(
        API_BASE_URL + "/users/user_id",
        [{"json": reject}, {"json": {"data": [{"id": 1}]}}],
    )
    refresh = requests_mock.post(URL_OAUTH_TOKEN, json={"data": [NEW]})
    assert FlumeClient(auth).get_user()["id"] == 1
    assert refresh.last_request.json()["refresh_token"] == "peer"
    assert (
        endpoint.last_request.headers["Authorization"]
        == "Bearer " + NEW["access_token"]
    )


def test_reload_during_refresh(tmp_path, requests_mock):
    path = tmp_path / "token"
    path.write_text(json.dumps(TOKEN))
    auth = PersonalAuth(*CREDS, flume_token_file=path)
    stale = PersonalAuth(*CREDS, flume_token_file=path)
    started, release, loading = Event(), Event(), Event()

    def reply(request, context):
        started.set()
        assert release.wait(5)
        return {"data": [NEW]}

    def reload():
        loading.set()
        return PersonalAuth(*CREDS, flume_token_file=str(path))

    refresh = requests_mock.post(URL_OAUTH_TOKEN, json=reply)
    with ThreadPoolExecutor(max_workers=2) as pool:
        rotating = pool.submit(auth.refresh_token)
        try:
            assert started.wait(5)
            loading_auth = pool.submit(reload)
            assert loading.wait(5)
            assert not loading_auth.done()
        finally:
            release.set()
        rotating.result(timeout=5)
        assert loading_auth.result(timeout=5).token == NEW
    stale.refresh_token()
    assert refresh.call_count == 1
    assert stale.token == read(path) == NEW


def test_failed_atomic_write(tmp_path, monkeypatch, requests_mock):
    path = tmp_path / "token"
    path.write_text(json.dumps(TOKEN))
    auth = PersonalAuth(*CREDS, flume_token_file=path)
    refresh = requests_mock.post(URL_OAUTH_TOKEN, json={"data": [NEW]})

    def fail(*args):
        raise PermissionError

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail)
        with pytest.raises(PermissionError):
            auth.refresh_token()
        assert read(path) == TOKEN
        assert list(tmp_path.iterdir()) == [path]
    assert PersonalAuth(*CREDS, flume_token_file=path).token == read(path) == NEW
    assert refresh.call_count == 1


def test_publish_validated_login(tmp_path, requests_mock):
    path = tmp_path / "token"
    requests_mock.post(URL_OAUTH_TOKEN, json={"data": [TOKEN]})
    old = PersonalAuth(*CREDS, flume_token_file=path)
    assert read(path) == TOKEN
    validated = PersonalAuth(*CREDS, flume_token=NEW)
    assert read(path) == TOKEN
    validated.save_token_file(path)
    old.ensure_valid()
    assert old.token == read(path) == NEW
    with pytest.raises(ValueError):
        old.save_token_file(path)


@pytest.mark.parametrize(
    ("response", "error"),
    [
        ({}, FlumeResponseError),
        (
            dict(
                NEW,
                access_token=jwt.encode(
                    {"user_id": "other", "exp": 29999999997}, "y" * 32
                ),
            ),
            FlumeAuthError,
        ),
    ],
)
def test_rejected_response_preserves_cache(tmp_path, requests_mock, response, error):
    path = tmp_path / "token"
    path.write_text(json.dumps(TOKEN))
    auth = PersonalAuth(*CREDS, flume_token_file=path)
    requests_mock.post(URL_OAUTH_TOKEN, json={"data": [response]})
    with pytest.raises(error):
        auth.refresh_token()
    assert read(path) == TOKEN


def test_reauth_during_refresh(tmp_path, requests_mock):
    """An older client finishing a rotation cannot overwrite the new login."""
    path = tmp_path / "token"
    path.write_text(json.dumps(TOKEN))
    old = PersonalAuth(*CREDS, flume_token_file=path)
    replacement = dict(NEW, refresh_token="new-login")
    validated = PersonalAuth(*CREDS, flume_token=replacement)
    refreshing, release, saving = Event(), Event(), Event()

    def reply(request, context):
        refreshing.set()
        assert release.wait(5)
        return {"data": [NEW]}

    def save():
        saving.set()
        validated.save_token_file(path)

    requests_mock.post(URL_OAUTH_TOKEN, json=reply)
    with ThreadPoolExecutor(max_workers=2) as pool:
        rotation = pool.submit(old.refresh_token)
        try:
            assert refreshing.wait(5)
            publication = pool.submit(save)
            assert saving.wait(5)
            assert not publication.done()
        finally:
            release.set()
        rotation.result(timeout=5)
        publication.result(timeout=5)
    old.ensure_valid()
    assert old.token == read(path) == replacement


def test_failed_reauth_write_keeps_previous_login(tmp_path, monkeypatch):
    path = tmp_path / "token"
    path.write_text(json.dumps(TOKEN))
    old = PersonalAuth(*CREDS, flume_token_file=path)
    validated = PersonalAuth(*CREDS, flume_token=NEW)

    def fail(*args):
        raise PermissionError

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail)
        with pytest.raises(PermissionError):
            validated.save_token_file(path)
    old.ensure_valid()
    assert old.token == read(path) == TOKEN
