"""Process-local coordination for Personal API token files."""

import asyncio
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock, RLock
from typing import Mapping
from weakref import WeakValueDictionary

from .types import FlumeToken

_files: WeakValueDictionary[Path, "TokenFile"] = WeakValueDictionary()
# Keep failed writes across client lifetimes without retaining an event loop.
_pending: dict[Path, FlumeToken] = {}
_registry_lock = Lock()


def token_file(
    path: str | Path, loop: asyncio.AbstractEventLoop | None = None
) -> "TokenFile":
    """Share one refresh lock across overlapping clients for the same file."""
    path = Path(path).resolve()
    with _registry_lock:
        current = _files.get(path)
        if current is None:
            current = _files[path] = TokenFile(path, loop)
        elif current.loop is not loop:
            raise ValueError(
                "Use a separate token path for each event loop or synchronous client group"
            )
        return current


class TokenFile:
    """Callers hold the file lock across reading, exchanging and saving a token."""

    def __init__(self, path: Path, loop: asyncio.AbstractEventLoop | None) -> None:
        self.loop = loop
        self.async_lock = asyncio.Lock()
        self.path = path
        self.lock = RLock()
        self.latest = _pending.get(path)
        self.dirty = self.latest is not None

    def load(self) -> Mapping[str, object] | None:
        self.flush()
        try:
            data = json.loads(self.path.read_bytes())
        except (FileNotFoundError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def save(self, token: FlumeToken) -> None:
        # A failed write must never cause the next client to reuse a spent grant.
        self.latest = token.copy()
        self.dirty = True
        self.flush()

    def flush(self) -> None:
        if not self.dirty:
            return
        assert self.latest is not None
        try:
            self.replace(self.latest)
        except OSError:
            with _registry_lock:
                _pending[self.path] = self.latest
            raise

    def replace(self, token: FlumeToken) -> None:
        """Publish a validated login to other clients only after the write succeeds."""
        temporary = NamedTemporaryFile(
            dir=self.path.parent, mode="w", encoding="utf-8", delete=False
        )
        try:
            with temporary:
                json.dump(token, temporary)
            os.replace(temporary.name, self.path)
            with _registry_lock:
                _pending.pop(self.path, None)
            self.latest = token.copy()
            self.dirty = False
        finally:
            Path(temporary.name).unlink(missing_ok=True)
