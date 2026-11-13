"""Local file storage for uploads.

Keys are built from UUIDs only (`{workspace_id}/{document_id}`), never from
user-supplied filenames, and every resolved path is checked to stay inside the
storage root. Files are written atomically with owner-only permissions.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path


def storage_key(workspace_id: uuid.UUID, document_id: uuid.UUID) -> str:
    return f"{workspace_id}/{document_id}"


class FileStorage:
    def __init__(self, root: Path) -> None:
        self._root = (root / "uploads").resolve()

    def _path(self, key: str) -> Path:
        path = (self._root / key).resolve()
        if not path.is_relative_to(self._root) or path == self._root:
            raise ValueError("storage key escapes the storage root")
        return path

    def _save(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)

    async def save(self, key: str, data: bytes) -> None:
        await asyncio.to_thread(self._save, key, data)

    async def read(self, key: str) -> bytes:
        return await asyncio.to_thread(self._path(key).read_bytes)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, missing_ok=True)
