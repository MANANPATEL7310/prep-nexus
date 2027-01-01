"""Background job listing, detail/progress polling, manual processing, and retry endpoints."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from backend.app.core.security import get_current_profile
from backend.app.database.session import get_db
from backend.app.models.workspace import Profile
from backend.app.schemas.job import (
    JobAttemptResponse,
    JobDetailResponse,
    JobListResponse,
    JobResponse,
    ProcessDocumentRequest,
)
from backend.app.services import job_service

router = APIRouter(tags=["jobs"])


@router.get("/workspaces/{workspace_id}/jobs", response_model=JobListResponse)
def list_workspace_jobs(
    workspace_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> JobListResponse:
    jobs = job_service.list_workspace_jobs(
        db,
        workspace_id=workspace_id,
        owner_id=profile.id,
    )
    return JobListResponse(
        jobs=[JobResponse.model_validate(j) for j in jobs],
        total=len(jobs),
    )


@router.get("/jobs/{job_id}", response_model=JobDetailResponse)
def get_job_detail(
    job_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> JobDetailResponse:
    job, attempts = job_service.get_job_detail(
        db,
        job_id=job_id,
        owner_id=profile.id,
    )
    base = JobResponse.model_validate(job)
    return JobDetailResponse(
        **base.model_dump(),
        attempt_history=[JobAttemptResponse.model_validate(a) for a in attempts],
    )


@router.post(
    "/documents/{document_id}/process",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def process_document_endpoint(
    document_id: str,
    payload: ProcessDocumentRequest | None = None,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> JobResponse:
    """Manually trigger ingestion or reprocessing (blocks duplicate active jobs)."""
    job = job_service.enqueue_document_ingestion(
        db,
        document_id=document_id,
        owner_id=profile.id,
        run_vision=payload.run_vision if payload is not None else None,
        return_existing_if_active=False,
    )
    return JobResponse.model_validate(job)


@router.post("/jobs/{job_id}/retry", response_model=JobResponse)
def retry_job_endpoint(
    job_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> JobResponse:
    """Retry a failed job whose failure was marked retryable."""
    job = job_service.retry_failed_job(
        db,
        job_id=job_id,
        owner_id=profile.id,
    )
    return JobResponse.model_validate(job)
