"""Versioned study guides and structured section records ready for Phase 11 rendering."""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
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


class StudyGuide(Base):
    """One versioned study guide request (Concept or Q&A mode) decoupled from PDF/DOCX export."""

    __tablename__ = "study_guides"
    __table_args__ = (
        Index("ix_study_guides_workspace_created", "workspace_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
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
    job_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("jobs.id", ondelete="SET NULL"),
        nullable=True,
    )

    title: Mapped[str] = mapped_column(String(240), nullable=False)
    # concept | qa
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default="concept")
    # strict | supplemented (supplemented reserved for future external sources)
    grounding_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="strict")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # queued | generating | completed | completed_with_warnings | failed
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="queued")
    use_llm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    selected_topic_ids_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    tokens_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    token_budget: Mapped[int] = mapped_column(Integer, nullable=False, default=120000)
    validation_report_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    export_keys_json: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class GuideSection(Base):
    """One generated, citation-validated section inside a StudyGuide (cached by cache_key)."""

    __tablename__ = "guide_sections"
    __table_args__ = (
        UniqueConstraint("guide_id", "section_order", name="uq_guide_sections_order"),
        Index("ix_guide_sections_workspace_cache", "workspace_id", "cache_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    guide_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("study_guides.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    topic_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("topics.id", ondelete="SET NULL"),
        nullable=True,
    )

    section_order: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unit_name: Mapped[str | None] = mapped_column(String(240), nullable=True)
    topic_name: Mapped[str] = mapped_column(String(240), nullable=False)
    coverage_status: Mapped[str] = mapped_column(String(20), nullable=False, default="COVERED")
    # concept | qa | missing_placeholder
    section_kind: Mapped[str] = mapped_column(String(30), nullable=False, default="concept")

    content_markdown: Mapped[str] = mapped_column(Text, nullable=False, default="")
    citations_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    visual_plan_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    qa_items_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    warnings_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    cache_key: Mapped[str] = mapped_column(String(64), nullable=False)
    cache_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tokens_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )
