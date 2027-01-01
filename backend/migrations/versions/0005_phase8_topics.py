"""Create topics, topic_sources, and topic_normalization_decisions tables.

Revision ID: 0005_phase8_topics
Revises: 0004_phase7_chunks
Create Date: 2027-01-01
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_phase8_topics"
down_revision: Union[str, Sequence[str], None] = "0004_phase7_chunks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "topics",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=240), nullable=False),
        sa.Column("normalized_key", sa.String(length=240), nullable=False),
        sa.Column("unit_name", sa.String(length=240), nullable=True),
        sa.Column("unit_number", sa.Integer(), nullable=True),
        sa.Column("display_order", sa.Integer(), nullable=False),
        sa.Column("from_syllabus", sa.Boolean(), nullable=False),
        sa.Column("aliases_json", sa.JSON(), nullable=False),
        sa.Column("coverage_status", sa.String(length=20), nullable=False),
        sa.Column("meaningful_word_count", sa.Integer(), nullable=False),
        sa.Column("visual_count", sa.Integer(), nullable=False),
        sa.Column("table_count", sa.Integer(), nullable=False),
        sa.Column("coverage_reason", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_topics_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["profiles.id"],
            name=op.f("fk_topics_owner_id_profiles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_topics")),
        sa.UniqueConstraint("workspace_id", "normalized_key", name="uq_topics_workspace_key"),
    )
    op.create_index(op.f("ix_topics_workspace_id"), "topics", ["workspace_id"])
    op.create_index(op.f("ix_topics_owner_id"), "topics", ["owner_id"])
    op.create_index(
        "ix_topics_workspace_unit_order",
        "topics",
        ["workspace_id", "unit_number", "display_order"],
    )

    op.create_table(
        "topic_sources",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("topic_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("chunk_id", sa.String(length=36), nullable=True),
        sa.Column("ir_element_id", sa.String(length=120), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("source_type", sa.String(length=30), nullable=False),
        sa.Column("asset_key", sa.Text(), nullable=True),
        sa.Column("relevance_score", sa.Float(), nullable=False),
        sa.Column("match_reason", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["topic_id"],
            ["topics.id"],
            name=op.f("fk_topic_sources_topic_id_topics"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_topic_sources_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_topic_sources_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["chunk_id"],
            ["chunks.id"],
            name=op.f("fk_topic_sources_chunk_id_chunks"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_topic_sources")),
    )
    op.create_index("ix_topic_sources_topic", "topic_sources", ["topic_id"])
    op.create_index(op.f("ix_topic_sources_workspace_id"), "topic_sources", ["workspace_id"])
    op.create_index(
        "ix_topic_sources_workspace_doc",
        "topic_sources",
        ["workspace_id", "document_id"],
    )

    op.create_table(
        "topic_normalization_decisions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("key_a", sa.String(length=240), nullable=False),
        sa.Column("key_b", sa.String(length=240), nullable=False),
        sa.Column("should_merge", sa.Boolean(), nullable=False),
        sa.Column("canonical_name", sa.String(length=240), nullable=True),
        sa.Column("decision_source", sa.String(length=40), nullable=False),
        sa.Column("similarity_score", sa.Float(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_topic_normalization_decisions_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_topic_normalization_decisions")),
        sa.UniqueConstraint(
            "workspace_id",
            "key_a",
            "key_b",
            name="uq_topic_norm_decision_pair",
        ),
    )
    op.create_index(
        op.f("ix_topic_normalization_decisions_workspace_id"),
        "topic_normalization_decisions",
        ["workspace_id"],
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_topic_normalization_decisions_workspace_id"),
        table_name="topic_normalization_decisions",
    )
    op.drop_table("topic_normalization_decisions")
    op.drop_index("ix_topic_sources_workspace_doc", table_name="topic_sources")
    op.drop_index(op.f("ix_topic_sources_workspace_id"), table_name="topic_sources")
    op.drop_index("ix_topic_sources_topic", table_name="topic_sources")
    op.drop_table("topic_sources")
    op.drop_index("ix_topics_workspace_unit_order", table_name="topics")
    op.drop_index(op.f("ix_topics_owner_id"), table_name="topics")
    op.drop_index(op.f("ix_topics_workspace_id"), table_name="topics")
    op.drop_table("topics")
