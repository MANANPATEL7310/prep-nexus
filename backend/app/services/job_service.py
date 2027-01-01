"""Job orchestration service with ownership checks, duplicate guards, and retry rules."""

from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.exceptions import (
    AppError,
    BadRequestError,
    ForbiddenError,
    NotFoundError,
)
from backend.app.models.job import JobAttempt, ProcessingJob
from backend.app.repositories import job_repository as job_repo
from backend.app.services import document_service, workspace_service


class JobConflictError(AppError):
    status_code = 409
    error_code = "job_conflict"


def get_owned_job(db: Session, *, job_id: str, owner_id: str) -> ProcessingJob:
    job = job_repo.get_job_by_id(db, job_id)
    if job is None:
        raise NotFoundError(f"Job '{job_id}' not found.")
    if job.owner_id != owner_id:
        raise ForbiddenError("You do not have access to this job.")
    return job


def get_job_detail(
    db: Session,
    *,
    job_id: str,
    owner_id: str,
) -> tuple[ProcessingJob, list[JobAttempt]]:
    job = get_owned_job(db, job_id=job_id, owner_id=owner_id)
    attempts = job_repo.list_job_attempts(db, job.id)
    return job, attempts


def list_workspace_jobs(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
) -> list[ProcessingJob]:
    workspace_service.get_owned_workspace(db, workspace_id=workspace_id, owner_id=owner_id)
    return job_repo.list_workspace_jobs(db, workspace_id)


def enqueue_document_ingestion(
    db: Session,
    *,
    document_id: str,
    owner_id: str,
    run_vision: bool | None = None,
    return_existing_if_active: bool = False,
    commit: bool = True,
) -> ProcessingJob:
    """Queue an ingestion job for an uploaded document while preventing duplicate active jobs."""
    settings = get_settings()
    doc = document_service.get_owned_document(db, document_id=document_id, owner_id=owner_id)
    if doc.status != "uploaded":
        raise BadRequestError(
            f"Document must be uploaded before processing (current status: '{doc.status}').",
            error_code="document_not_ready",
        )

    existing = job_repo.get_active_job_for_document(
        db, document_id=doc.id, job_type="ingestion"
    )
    if existing is not None:
        if return_existing_if_active:
            return existing
        raise JobConflictError(
            f"An ingestion job is already {existing.status} for this document (job_id={existing.id}).",
            error_code="duplicate_active_job",
        )

    effective_vision = (
        settings.ingestion_run_vision if run_vision is None else bool(run_vision)
    )
    job = job_repo.create_job(
        db,
        workspace_id=doc.workspace_id,
        owner_id=owner_id,
        document_id=doc.id,
        job_type="ingestion",
        run_vision=effective_vision,
        max_attempts=settings.ingestion_max_attempts,
        checkpoint_json={"completed_stages": []},
    )
    if commit:
        db.commit()
        db.refresh(job)
    return job


def retry_failed_job(
    db: Session,
    *,
    job_id: str,
    owner_id: str,
) -> ProcessingJob:
    """Retry a failed job (only when it is not active and has no duplicate active job)."""
    job = get_owned_job(db, job_id=job_id, owner_id=owner_id)
    if job.status in job_repo.ACTIVE_JOB_STATUSES:
        raise JobConflictError(
            f"Job '{job.id}' is already {job.status}.",
            error_code="job_already_active",
        )
    if job.status != "failed":
        raise BadRequestError(
            f"Only failed jobs can be retried (current status: '{job.status}').",
            error_code="job_not_failed",
        )
    if not job.error_retryable:
        raise JobConflictError(
            "This failure is marked non-retryable. Fix the document or use POST /documents/{id}/process to start a fresh run.",
            error_code="job_not_retryable",
        )
    if job.document_id is not None:
        active = job_repo.get_active_job_for_document(
            db, document_id=job.document_id, job_type=job.job_type
        )
        if active is not None and active.id != job.id:
            raise JobConflictError(
                f"Another active job already exists for this document (job_id={active.id}).",
                error_code="duplicate_active_job",
            )

    job_repo.reset_job_for_manual_retry(db, job)
    db.commit()
    db.refresh(job)
    return job
