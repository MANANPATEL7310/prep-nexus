"""Transactional repository queries for storage reservations and quota totals."""

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models.usage import StorageReservation


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def release_expired_reservations(db: Session, *, now: datetime | None = None) -> int:
    """Mark expired pending reservations as released so quota stays accurate."""
    cutoff = now or _utcnow()
    stmt = select(StorageReservation).where(
        StorageReservation.status == "reserved",
        StorageReservation.expires_at < cutoff,
    )
    expired = list(db.scalars(stmt).all())
    for row in expired:
        row.status = "released"
        row.updated_at = cutoff
    if expired:
        db.flush()
    return len(expired)


def get_storage_totals(db: Session) -> tuple[int, int]:
    """Return (committed_bytes, active_reserved_bytes) across the whole bucket."""
    committed = db.scalar(
        select(func.coalesce(func.sum(StorageReservation.actual_bytes), 0)).where(
            StorageReservation.status == "committed"
        )
    )
    reserved = db.scalar(
        select(func.coalesce(func.sum(StorageReservation.reserved_bytes), 0)).where(
            StorageReservation.status == "reserved"
        )
    )
    return int(committed or 0), int(reserved or 0)


def create_reservation(
    db: Session,
    *,
    document_id: str,
    workspace_id: str,
    owner_id: str,
    reserved_bytes: int,
    expires_at: datetime,
) -> StorageReservation:
    reservation = StorageReservation(
        document_id=document_id,
        workspace_id=workspace_id,
        owner_id=owner_id,
        reserved_bytes=reserved_bytes,
        status="reserved",
        expires_at=expires_at,
    )
    db.add(reservation)
    db.flush()
    return reservation


def get_reservation_by_document(
    db: Session,
    document_id: str,
) -> StorageReservation | None:
    return db.scalar(
        select(StorageReservation).where(StorageReservation.document_id == document_id)
    )


def commit_reservation(
    db: Session,
    reservation: StorageReservation,
    *,
    actual_bytes: int,
) -> StorageReservation:
    reservation.actual_bytes = actual_bytes
    reservation.status = "committed"
    reservation.updated_at = _utcnow()
    db.flush()
    return reservation


def release_reservation(
    db: Session,
    reservation: StorageReservation,
) -> StorageReservation:
    reservation.status = "released"
    reservation.updated_at = _utcnow()
    db.flush()
    return reservation
