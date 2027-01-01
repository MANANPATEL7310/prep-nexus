"""Storage quota checks, warning thresholds, and reservation reconciliation."""

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.exceptions import AppError
from backend.app.repositories import usage_repository as repo
from backend.app.schemas.document import StorageUsageOut


class StorageQuotaExceededError(AppError):
    status_code = 507
    error_code = "storage_quota_exceeded"


def get_storage_usage(db: Session) -> StorageUsageOut:
    """Compute live committed + reserved byte usage against R2 thresholds."""
    settings = get_settings()
    repo.release_expired_reservations(db)
    committed, reserved = repo.get_storage_totals(db)
    total = committed + reserved
    return StorageUsageOut(
        committed_bytes=committed,
        reserved_bytes=reserved,
        total_bytes=total,
        warn_bytes=settings.r2_storage_warn_bytes,
        limit_bytes=settings.r2_storage_limit_bytes,
        warning_active=total >= settings.r2_storage_warn_bytes,
        uploads_blocked=total >= settings.r2_storage_limit_bytes,
    )


def reserve_upload_bytes(
    db: Session,
    *,
    document_id: str,
    workspace_id: str,
    owner_id: str,
    size_bytes: int,
) -> tuple[bool, int, int]:
    """Atomically reserve bytes before issuing an upload URL.

    Returns `(storage_warning, projected_total_bytes, limit_bytes)`.
    """
    settings = get_settings()
    repo.release_expired_reservations(db)
    committed, reserved = repo.get_storage_totals(db)
    projected = committed + reserved + size_bytes

    if projected > settings.r2_storage_limit_bytes:
        raise StorageQuotaExceededError(
            "Storage limit reached (9 GB application cap). Delete unused files before uploading."
        )

    expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=settings.r2_presign_ttl_seconds + 300
    )
    repo.create_reservation(
        db,
        document_id=document_id,
        workspace_id=workspace_id,
        owner_id=owner_id,
        reserved_bytes=size_bytes,
        expires_at=expires_at,
    )
    warning_active = projected >= settings.r2_storage_warn_bytes
    return warning_active, projected, settings.r2_storage_limit_bytes


def reconcile_upload(db: Session, *, document_id: str, actual_bytes: int) -> None:
    settings = get_settings()
    reservation = repo.get_reservation_by_document(db, document_id)
    if reservation is None:
        return
    committed, reserved = repo.get_storage_totals(db)
    other_usage = committed + max(0, reserved - reservation.reserved_bytes)
    if other_usage + actual_bytes > settings.r2_storage_limit_bytes:
        repo.release_reservation(db, reservation)
        raise StorageQuotaExceededError(
            "Uploaded file exceeded the remaining storage quota and was rejected."
        )
    repo.commit_reservation(db, reservation, actual_bytes=actual_bytes)


def release_upload(db: Session, *, document_id: str) -> None:
    reservation = repo.get_reservation_by_document(db, document_id)
    if reservation is not None and reservation.status != "released":
        repo.release_reservation(db, reservation)
