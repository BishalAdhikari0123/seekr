from __future__ import annotations

import os
import uuid
from pathlib import Path

from app.core.security import decrypt_bytes, encrypt_bytes


class EncryptedCVStorage:
    """Store CV uploads as encrypted files under opaque UUID keys."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or Path(os.getenv("CV_STORAGE_DIR", "var/cvs"))

    def save(self, object_key: str, content: bytes) -> None:
        path = self._path_for(object_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = path.with_suffix(".tmp")
        temporary_path.write_bytes(encrypt_bytes(content))
        os.replace(temporary_path, path)

    def read(self, object_key: str) -> bytes:
        return decrypt_bytes(self._path_for(object_key).read_bytes())

    def delete(self, object_key: str) -> None:
        self._path_for(object_key).unlink(missing_ok=True)

    def _path_for(self, object_key: str) -> Path:
        try:
            parsed_key = uuid.UUID(hex=object_key)
        except (ValueError, AttributeError) as exc:
            raise ValueError("invalid CV storage key") from exc
        if parsed_key.hex != object_key:
            raise ValueError("invalid CV storage key")
        return self.root / parsed_key.hex
