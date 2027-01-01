"""Extracted Document IR elements persisted per document with private R2 asset keys and vision cache."""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_uuid() -> str:
    return str(uuid4())


class DocumentElement(Base):
    """One normalized element (heading, paragraph, table, figure, caption, etc.) extracted from a document."""

    __tablename__ = "elements"
    __table_args__ = (
        UniqueConstraint("document_id", "ir_element_id", name="uq_elements_document_ir_id"),
        Index("ix_elements_workspace_doc_order", "workspace_id", "document_id", "reading_order"),
        Index("ix_elements_workspace_asset_sha256", "workspace_id", "asset_sha256"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    ir_element_id: Mapped[str] = mapped_column(String(120), nullable=False)
    parent_ir_element_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    element_type: Mapped[str] = mapped_column(String(40), nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reading_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    bbox_json: Mapped[dict[str, float] | None] = mapped_column(JSON, nullable=True)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    table_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    asset_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    asset_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    asset_mime_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    asset_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    asset_height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ocr_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)

    # None | not_requested | completed | skipped_duplicate | skipped_irrelevant | skipped_cap | failed
    vision_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    vision_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    vision_metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    relationships_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
