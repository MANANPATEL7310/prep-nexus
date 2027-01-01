"""Private object-key generation and safe lifecycle helpers for R2 storage."""

import re
from pathlib import Path

from backend.app.providers.storage.r2_client import ObjectStorageClient, StoredObjectInfo

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(filename: str) -> str:
    """Strip directory components and unsafe characters from an uploaded filename."""
    basename = Path(filename.replace("\\", "/")).name.strip()
    cleaned = _SAFE_NAME_RE.sub("_", basename).strip("._")
    if not cleaned:
        return "document"
    return cleaned[:180]


def build_object_key(workspace_id: str, document_id: str, filename: str) -> str:
    """Generate a deterministic, private, traversal-safe R2 object key."""
    safe_name = sanitize_filename(filename)
    return f"workspaces/{workspace_id}/documents/{document_id}/{safe_name}"


def build_generated_key(workspace_id: str, job_id: str, filename: str) -> str:
    """Generate a private R2 key for exported PDF/DOCX or generated diagrams."""
    safe_name = sanitize_filename(filename)
    return f"workspaces/{workspace_id}/outputs/{job_id}/{safe_name}"


def verify_uploaded_object(
    storage: ObjectStorageClient,
    object_key: str,
) -> StoredObjectInfo | None:
    return storage.head_object(object_key)


def delete_stored_object(storage: ObjectStorageClient, object_key: str) -> None:
    storage.delete_object(object_key)
