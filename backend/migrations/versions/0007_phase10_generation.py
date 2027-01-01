"""Create study_guides and guide_sections tables for Phase 10 generation.

Revision ID: 0007_phase10_generation
Revises: 0006_phase9_questions
Create Date: 2027-01-01
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007_phase10_generation"
down_revision: Union[str, Sequence[str], None] = "0006_phase9_questions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "study_guides",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=True),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column("grounding_mode", sa.String(length=20), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("use_llm", sa.Boolean(), nullable=False),
        sa.Column("selected_topic_ids_json", sa.JSON(), nullable=False),
        sa.Column("tokens_used", sa.Integer(), nullable=False),
        sa.Column("token_budget", sa.Integer(), nullable=False),
        sa.Column("validation_report_json", sa.JSON(), nullable=False),
        sa.Column("export_keys_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_study_guides_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["profiles.id"],
            name=op.f("fk_study_guides_owner_id_profiles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_study_guides_job_id_jobs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_study_guides")),
    )
    op.create_index(op.f("ix_study_guides_workspace_id"), "study_guides", ["workspace_id"])
    op.create_index(op.f("ix_study_guides_owner_id"), "study_guides", ["owner_id"])
    op.create_index(
        "ix_study_guides_workspace_created",
        "study_guides",
        ["workspace_id", "created_at"],
    )

    op.create_table(
        "guide_sections",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("guide_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("topic_id", sa.String(length=36), nullable=True),
        sa.Column("section_order", sa.Integer(), nullable=False),
        sa.Column("unit_number", sa.Integer(), nullable=True),
        sa.Column("unit_name", sa.String(length=240), nullable=True),
        sa.Column("topic_name", sa.String(length=240), nullable=False),
        sa.Column("coverage_status", sa.String(length=20), nullable=False),
        sa.Column("section_kind", sa.String(length=30), nullable=False),
        sa.Column("content_markdown", sa.Text(), nullable=False),
        sa.Column("citations_json", sa.JSON(), nullable=False),
        sa.Column("visual_plan_json", sa.JSON(), nullable=False),
        sa.Column("qa_items_json", sa.JSON(), nullable=False),
        sa.Column("warnings_json", sa.JSON(), nullable=False),
        sa.Column("cache_key", sa.String(length=64), nullable=False),
        sa.Column("cache_hit", sa.Boolean(), nullable=False),
        sa.Column("tokens_used", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["guide_id"],
            ["study_guides.id"],
            name=op.f("fk_guide_sections_guide_id_study_guides"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_guide_sections_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["topic_id"],
            ["topics.id"],
            name=op.f("fk_guide_sections_topic_id_topics"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_guide_sections")),
        sa.UniqueConstraint("guide_id", "section_order", name="uq_guide_sections_order"),
    )
    op.create_index(op.f("ix_guide_sections_guide_id"), "guide_sections", ["guide_id"])
    op.create_index(op.f("ix_guide_sections_workspace_id"), "guide_sections", ["workspace_id"])
    op.create_index(
        "ix_guide_sections_workspace_cache",
        "guide_sections",
        ["workspace_id", "cache_key"],
    )


def downgrade() -> None:
    op.drop_index("ix_guide_sections_workspace_cache", table_name="guide_sections")
    op.drop_index(op.f("ix_guide_sections_workspace_id"), table_name="guide_sections")
    op.drop_index(op.f("ix_guide_sections_guide_id"), table_name="guide_sections")
    op.drop_table("guide_sections")
    op.drop_index("ix_study_guides_workspace_created", table_name="study_guides")
    op.drop_index(op.f("ix_study_guides_owner_id"), table_name="study_guides")
    op.drop_index(op.f("ix_study_guides_workspace_id"), table_name="study_guides")
    op.drop_table("study_guides")
