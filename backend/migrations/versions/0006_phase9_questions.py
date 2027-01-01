"""Create paper_questions and important_questions tables for Phase 9 exam analysis.

Revision ID: 0006_phase9_questions
Revises: 0005_phase8_topics
Create Date: 2027-01-01
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_phase9_questions"
down_revision: Union[str, Sequence[str], None] = "0005_phase8_topics"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "paper_questions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("topic_id", sa.String(length=36), nullable=True),
        sa.Column("paper_key", sa.String(length=80), nullable=False),
        sa.Column("paper_label", sa.String(length=200), nullable=False),
        sa.Column("exam_year", sa.Integer(), nullable=True),
        sa.Column("exam_type", sa.String(length=80), nullable=True),
        sa.Column("question_number", sa.String(length=40), nullable=False),
        sa.Column("subpart", sa.String(length=20), nullable=True),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("normalized_text", sa.Text(), nullable=False),
        sa.Column("marks", sa.Float(), nullable=True),
        sa.Column("page_start", sa.Integer(), nullable=True),
        sa.Column("page_end", sa.Integer(), nullable=True),
        sa.Column("source_document_ids_json", sa.JSON(), nullable=False),
        sa.Column("match_confidence", sa.Float(), nullable=True),
        sa.Column("match_reason", sa.String(length=120), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_paper_questions_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["profiles.id"],
            name=op.f("fk_paper_questions_owner_id_profiles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["topic_id"],
            ["topics.id"],
            name=op.f("fk_paper_questions_topic_id_topics"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_questions")),
    )
    op.create_index(op.f("ix_paper_questions_workspace_id"), "paper_questions", ["workspace_id"])
    op.create_index(op.f("ix_paper_questions_owner_id"), "paper_questions", ["owner_id"])
    op.create_index(
        "ix_paper_questions_workspace_paper",
        "paper_questions",
        ["workspace_id", "paper_key"],
    )
    op.create_index(
        "ix_paper_questions_workspace_topic",
        "paper_questions",
        ["workspace_id", "topic_id"],
    )

    op.create_table(
        "important_questions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("topic_id", sa.String(length=36), nullable=True),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("source_kind", sa.String(length=30), nullable=False),
        sa.Column("priority_tier", sa.String(length=20), nullable=False),
        sa.Column("priority_score", sa.Float(), nullable=False),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("topic_name", sa.String(length=240), nullable=True),
        sa.Column("distinct_paper_count", sa.Integer(), nullable=False),
        sa.Column("years_seen_json", sa.JSON(), nullable=False),
        sa.Column("avg_marks", sa.Float(), nullable=True),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_important_questions_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["profiles.id"],
            name=op.f("fk_important_questions_owner_id_profiles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["topic_id"],
            ["topics.id"],
            name=op.f("fk_important_questions_topic_id_topics"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_important_questions")),
    )
    op.create_index(
        op.f("ix_important_questions_workspace_id"),
        "important_questions",
        ["workspace_id"],
    )
    op.create_index(
        op.f("ix_important_questions_owner_id"),
        "important_questions",
        ["owner_id"],
    )
    op.create_index(
        "ix_important_questions_workspace_rank",
        "important_questions",
        ["workspace_id", "rank"],
    )


def downgrade() -> None:
    op.drop_index("ix_important_questions_workspace_rank", table_name="important_questions")
    op.drop_index(op.f("ix_important_questions_owner_id"), table_name="important_questions")
    op.drop_index(op.f("ix_important_questions_workspace_id"), table_name="important_questions")
    op.drop_table("important_questions")
    op.drop_index("ix_paper_questions_workspace_topic", table_name="paper_questions")
    op.drop_index("ix_paper_questions_workspace_paper", table_name="paper_questions")
    op.drop_index(op.f("ix_paper_questions_owner_id"), table_name="paper_questions")
    op.drop_index(op.f("ix_paper_questions_workspace_id"), table_name="paper_questions")
    op.drop_table("paper_questions")
