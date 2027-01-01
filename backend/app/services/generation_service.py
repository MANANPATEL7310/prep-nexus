"""Study guide queueing service enforcing workspace ownership and duplicate-job guards."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.exceptions import (
    AppError,
    BadRequestError,
    ForbiddenError,
    NotFoundError,
)
from backend.app.models.generation import GuideSection, StudyGuide
from backend.app.models.job import ProcessingJob
from backend.app.models.topic import Topic
from backend.app.repositories import generation_repository as gen_repo
from backend.app.repositories import job_repository as job_repo
from backend.app.schemas.generation import GenerateGuideRequest
from backend.app.services import workspace_service


class GenerationConflictError(AppError):
    status_code = 409
    error_code = "duplicate_generation_job"


def _active_generation_job(db: Session, *, workspace_id: str) -> ProcessingJob | None:
    return (
        db.execute(
            select(ProcessingJob)
            .where(
                ProcessingJob.workspace_id == workspace_id,
                ProcessingJob.job_type == "generation",
                ProcessingJob.status.in_(job_repo.ACTIVE_JOB_STATUSES),
            )
            .order_by(ProcessingJob.created_at.desc())
        )
        .scalars()
        .first()
    )


def enqueue_study_guide_generation(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
    payload: GenerateGuideRequest,
) -> tuple[StudyGuide, ProcessingJob, int]:
    settings = get_settings()
    ws = workspace_service.get_owned_workspace(db, workspace_id=workspace_id, owner_id=owner_id)

    active = _active_generation_job(db, workspace_id=workspace_id)
    if active is not None:
        raise GenerationConflictError(
            f"A study guide generation job is already {active.status} for this workspace (job_id={active.id})."
        )

    stmt = select(Topic).where(Topic.workspace_id == workspace_id)
    if payload.topic_ids:
        stmt = stmt.where(Topic.id.in_(payload.topic_ids))
    topics = list(db.execute(stmt).scalars().all())
    if not topics:
        raise BadRequestError(
            "No matching topics found. Run knowledge build (Phase 8) before generating a guide.",
            error_code="no_topics_found",
        )
    planned_count = min(len(topics), settings.generation_max_sections)

    budget = payload.token_budget or settings.generation_max_tokens_per_guide
    job = job_repo.create_job(
        db,
        workspace_id=workspace_id,
        owner_id=owner_id,
        document_id=None,
        job_type="generation",
        run_vision=False,
        max_attempts=settings.ingestion_max_attempts,
        checkpoint_json={"completed_sections": []},
    )
    title = (
        payload.title.strip()
        if payload.title and payload.title.strip()
        else f"{ws.subject_name} — {'Q&A' if payload.mode == 'qa' else 'Concept'} Study Guide"
    )
    guide = gen_repo.create_study_guide(
        db,
        workspace_id=workspace_id,
        owner_id=owner_id,
        job_id=job.id,
        title=title,
        mode=payload.mode,
        grounding_mode=payload.grounding_mode,
        use_llm=payload.use_llm,
        selected_topic_ids=list(payload.topic_ids or []),
        token_budget=budget,
    )
    job.checkpoint_json = {"guide_id": guide.id, "completed_sections": []}
    db.commit()
    db.refresh(guide)
    db.refresh(job)
    return guide, job, planned_count


def get_owned_guide_with_sections(
    db: Session,
    *,
    guide_id: str,
    owner_id: str,
) -> tuple[StudyGuide, list[GuideSection]]:
    guide = gen_repo.get_guide_by_id(db, guide_id)
    if guide is None:
        raise NotFoundError(f"Study guide '{guide_id}' not found.")
    if guide.owner_id != owner_id:
        raise ForbiddenError("You do not have access to this study guide.")
    sections = gen_repo.list_guide_sections(db, guide_id=guide.id)
    return guide, sections


def list_workspace_guides(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
) -> list[StudyGuide]:
    workspace_service.get_owned_workspace(db, workspace_id=workspace_id, owner_id=owner_id)
    return gen_repo.list_workspace_guides(db, workspace_id=workspace_id)
