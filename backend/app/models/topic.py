"""Canonical topics, aliases, source mappings, and cached normalization decisions."""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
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


class Topic(Base):
    """Canonical unit or topic inside a workspace, with aliases and coverage heuristic."""

    __tablename__ = "topics"
    __table_args__ = (
        UniqueConstraint("workspace_id", "normalized_key", name="uq_topics_workspace_key"),
        Index("ix_topics_workspace_unit_order", "workspace_id", "unit_number", "display_order"),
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

    name: Mapped[str] = mapped_column(String(240), nullable=False)
    normalized_key: Mapped[str] = mapped_column(String(240), nullable=False)
    unit_name: Mapped[str | None] = mapped_column(String(240), nullable=True)
    unit_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    from_syllabus: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    aliases_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # COVERED | THIN | VISUAL_ONLY | MISSING
    coverage_status: Mapped[str] = mapped_column(String(20), nullable=False, default="MISSING")
    meaningful_word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    visual_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    table_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    coverage_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class TopicSource(Base):
    """Exact evidence link from a canonical Topic back to a document element/chunk/figure."""

    __tablename__ = "topic_sources"
    __table_args__ = (
        Index("ix_topic_sources_topic", "topic_id"),
        Index("ix_topic_sources_workspace_doc", "workspace_id", "document_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    topic_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
    )
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    document_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    chunk_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("chunks.id", ondelete="SET NULL"),
        nullable=True,
    )
    ir_element_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False, default="chunk")
    asset_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    relevance_score: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    match_reason: Mapped[str | None] = mapped_column(String(120), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class TopicNormalizationDecision(Base):
    """Cached merge/keep-separate decision for a topic pair within a workspace."""

    __tablename__ = "topic_normalization_decisions"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "key_a",
            "key_b",
            name="uq_topic_norm_decision_pair",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    key_a: Mapped[str] = mapped_column(String(240), nullable=False)
    key_b: Mapped[str] = mapped_column(String(240), nullable=False)
    should_merge: Mapped[bool] = mapped_column(Boolean, nullable=False)
    canonical_name: Mapped[str | None] = mapped_column(String(240), nullable=True)
    decision_source: Mapped[str] = mapped_column(String(40), nullable=False, default="rule")
    similarity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
