"""Workspace-isolated persistence and section-cache lookup for StudyGuide and GuideSection."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models.generation import GuideSection, StudyGuide


def next_guide_version(db: Session, *, workspace_id: str, mode: str) -> int:
    current = db.execute(
        select(func.max(StudyGuide.version)).where(
            StudyGuide.workspace_id == workspace_id,
            StudyGuide.mode == mode,
        )
    ).scalar_one_or_none()
    return int(current or 0) + 1


def create_study_guide(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
    job_id: str | None,
    title: str,
    mode: str,
    grounding_mode: str,
    use_llm: bool,
    selected_topic_ids: list[str],
    token_budget: int,
) -> StudyGuide:
    guide = StudyGuide(
        workspace_id=workspace_id,
        owner_id=owner_id,
        job_id=job_id,
        title=title[:240],
        mode=mode,
        grounding_mode=grounding_mode,
        version=next_guide_version(db, workspace_id=workspace_id, mode=mode),
        status="queued",
        use_llm=use_llm,
        selected_topic_ids_json=list(selected_topic_ids),
        token_budget=token_budget,
    )
    db.add(guide)
    db.flush()
    return guide


def get_guide_by_id(db: Session, guide_id: str) -> StudyGuide | None:
    return db.execute(select(StudyGuide).where(StudyGuide.id == guide_id)).scalar_one_or_none()


def list_workspace_guides(db: Session, *, workspace_id: str) -> list[StudyGuide]:
    return list(
        db.execute(
            select(StudyGuide)
            .where(StudyGuide.workspace_id == workspace_id)
            .order_by(StudyGuide.created_at.desc())
        )
        .scalars()
        .all()
    )


def list_guide_sections(db: Session, *, guide_id: str) -> list[GuideSection]:
    return list(
        db.execute(
            select(GuideSection)
            .where(GuideSection.guide_id == guide_id)
            .order_by(GuideSection.section_order.asc())
        )
        .scalars()
        .all()
    )


def find_cached_section(
    db: Session,
    *,
    workspace_id: str,
    cache_key: str,
) -> GuideSection | None:
    """Return a previously generated reusable section in the SAME workspace."""
    return (
        db.execute(
            select(GuideSection)
            .where(
                GuideSection.workspace_id == workspace_id,
                GuideSection.cache_key == cache_key,
                GuideSection.content_markdown != "",
            )
            .order_by(GuideSection.created_at.desc())
        )
        .scalars()
        .first()
    )


def upsert_guide_section(
    db: Session,
    *,
    guide_id: str,
    workspace_id: str,
    topic_id: str | None,
    section_order: int,
    unit_number: int | None,
    unit_name: str | None,
    topic_name: str,
    coverage_status: str,
    section_kind: str,
    content_markdown: str,
    citations: list[dict[str, Any]],
    visual_plan: list[dict[str, Any]],
    qa_items: list[dict[str, Any]],
    warnings: list[str],
    cache_key: str,
    cache_hit: bool,
    tokens_used: int,
) -> GuideSection:
    row = db.execute(
        select(GuideSection).where(
            GuideSection.guide_id == guide_id,
            GuideSection.section_order == section_order,
        )
    ).scalar_one_or_none()
    if row is None:
        row = GuideSection(
            guide_id=guide_id,
            workspace_id=workspace_id,
            section_order=section_order,
            topic_name=topic_name[:240],
            cache_key=cache_key,
        )
        db.add(row)

    row.topic_id = topic_id
    row.unit_number = unit_number
    row.unit_name = unit_name[:240] if unit_name else None
    row.topic_name = topic_name[:240]
    row.coverage_status = coverage_status
    row.section_kind = section_kind
    row.content_markdown = content_markdown
    row.citations_json = list(citations)
    row.visual_plan_json = list(visual_plan)
    row.qa_items_json = list(qa_items)
    row.warnings_json = list(warnings)
    row.cache_key = cache_key
    row.cache_hit = cache_hit
    row.tokens_used = tokens_used
    db.flush()
    return row
