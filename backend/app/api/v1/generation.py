"""Async study guide generation endpoints (HTTP 202 + background job tracking)."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from backend.app.core.security import get_current_profile
from backend.app.database.session import get_db
from backend.app.models.generation import GuideSection, StudyGuide
from backend.app.models.workspace import Profile
from backend.app.schemas.generation import (
    GenerateGuideAcceptedResponse,
    GenerateGuideRequest,
    GuideSectionOut,
    StudyGuideDetailOut,
    StudyGuideSummaryOut,
)
from backend.app.services import generation_service as service

router = APIRouter(tags=["generation"])


def _to_summary(guide: StudyGuide) -> StudyGuideSummaryOut:
    return StudyGuideSummaryOut(
        id=guide.id,
        workspace_id=guide.workspace_id,
        job_id=guide.job_id,
        title=guide.title,
        mode=guide.mode,
        grounding_mode=guide.grounding_mode,
        version=guide.version,
        status=guide.status,
        use_llm=guide.use_llm,
        tokens_used=guide.tokens_used,
        token_budget=guide.token_budget,
        validation_report=dict(guide.validation_report_json or {}),
        export_keys=dict(guide.export_keys_json or {}),
        created_at=guide.created_at,
        updated_at=guide.updated_at,
    )


def _to_section_out(sec: GuideSection) -> GuideSectionOut:
    return GuideSectionOut(
        id=sec.id,
        section_order=sec.section_order,
        unit_number=sec.unit_number,
        unit_name=sec.unit_name,
        topic_id=sec.topic_id,
        topic_name=sec.topic_name,
        coverage_status=sec.coverage_status,
        section_kind=sec.section_kind,
        content_markdown=sec.content_markdown,
        citations=list(sec.citations_json or []),
        visual_plan=list(sec.visual_plan_json or []),
        qa_items=list(sec.qa_items_json or []),
        warnings=list(sec.warnings_json or []),
        cache_hit=sec.cache_hit,
        tokens_used=sec.tokens_used,
    )


@router.post(
    "/workspaces/{workspace_id}/guides/generate",
    response_model=GenerateGuideAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_guide_generation(
    workspace_id: str,
    payload: GenerateGuideRequest,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> GenerateGuideAcceptedResponse:
    """Enqueue async study guide generation and return HTTP 202 with job_id immediately."""
    guide, job, planned_count = service.enqueue_study_guide_generation(
        db,
        workspace_id=workspace_id,
        owner_id=profile.id,
        payload=payload,
    )
    return GenerateGuideAcceptedResponse(
        guide_id=guide.id,
        job_id=job.id,
        workspace_id=workspace_id,
        mode=payload.mode,
        grounding_mode=payload.grounding_mode,
        status=job.status,
        planned_sections=planned_count,
    )


@router.get("/workspaces/{workspace_id}/guides", response_model=list[StudyGuideSummaryOut])
def list_guides(
    workspace_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> list[StudyGuideSummaryOut]:
    guides = service.list_workspace_guides(
        db, workspace_id=workspace_id, owner_id=profile.id
    )
    return [_to_summary(g) for g in guides]


@router.get("/guides/{guide_id}", response_model=StudyGuideDetailOut)
def get_guide_detail(
    guide_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> StudyGuideDetailOut:
    guide, sections = service.get_owned_guide_with_sections(
        db, guide_id=guide_id, owner_id=profile.id
    )
    summary = _to_summary(guide)
    return StudyGuideDetailOut(
        **summary.model_dump(),
        sections=[_to_section_out(s) for s in sections],
    )
