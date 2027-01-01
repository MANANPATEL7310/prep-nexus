"""Historical past-paper questions and ranked important/practice questions."""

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
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_uuid() -> str:
    return str(uuid4())


class PaperQuestion(Base):
    """One question or subpart extracted from a stitched past exam paper (grouped by paper_group_id)."""

    __tablename__ = "paper_questions"
    __table_args__ = (
        Index("ix_paper_questions_workspace_paper", "workspace_id", "paper_key"),
        Index("ix_paper_questions_workspace_topic", "workspace_id", "topic_id"),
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
    topic_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("topics.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Logical paper identifier (paper_group_id if multi-photo, else document_id)
    paper_key: Mapped[str] = mapped_column(String(80), nullable=False)
    paper_label: Mapped[str] = mapped_column(String(200), nullable=False)
    exam_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exam_type: Mapped[str | None] = mapped_column(String(80), nullable=True)

    question_number: Mapped[str] = mapped_column(String(40), nullable=False)
    subpart: Mapped[str | None] = mapped_column(String(20), nullable=True)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    marks: Mapped[float | None] = mapped_column(Float, nullable=True)

    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_document_ids_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    match_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    match_reason: Mapped[str | None] = mapped_column(String(120), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class ImportantQuestion(Base):
    """Ranked exam priority entry (explicitly distinguishing historical vs generated practice)."""

    __tablename__ = "important_questions"
    __table_args__ = (
        Index("ix_important_questions_workspace_rank", "workspace_id", "rank"),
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
    topic_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("topics.id", ondelete="SET NULL"),
        nullable=True,
    )

    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    # historical | practice_generated
    source_kind: Mapped[str] = mapped_column(String(30), nullable=False)
    # high | medium | low
    priority_tier: Mapped[str] = mapped_column(String(20), nullable=False, default="medium")
    priority_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    topic_name: Mapped[str | None] = mapped_column(String(240), nullable=True)
    distinct_paper_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    years_seen_json: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    avg_marks: Mapped[float | None] = mapped_column(Float, nullable=True)
    evidence_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
