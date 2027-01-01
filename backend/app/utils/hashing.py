"""Content checksum helpers for upload deduplication and integrity checks."""

import hashlib
import re
from pathlib import Path

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(file_path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(file_path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_valid_sha256(value: str | None) -> bool:
    return bool(value and _SHA256_RE.match(value.lower()))
