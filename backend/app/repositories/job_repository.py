"""Database persistence for durable jobs, stage checkpoints, and attempt audit records."""

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.job import JobAttempt, ProcessingJob

ACTIVE_JOB_STATUSES = ("pending", "running")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_job_by_id(db: Session, job_id: str) -> ProcessingJob | None:
    return db.execute(
        select(ProcessingJob).where(ProcessingJob.id == job_id)
    ).scalar_one_or_none()


def get_active_job_for_document(
    db: Session,
    *,
    document_id: str,
    job_type: str = "ingestion",
) -> ProcessingJob | None:
    return (
        db.execute(
            select(ProcessingJob)
            .where(
                ProcessingJob.document_id == document_id,
                ProcessingJob.job_type == job_type,
                ProcessingJob.status.in_(ACTIVE_JOB_STATUSES),
            )
            .order_by(ProcessingJob.created_at.desc())
        )
        .scalars()
        .first()
    )


def list_workspace_jobs(db: Session, workspace_id: str) -> list[ProcessingJob]:
    return list(
        db.execute(
            select(ProcessingJob)
            .where(ProcessingJob.workspace_id == workspace_id)
            .order_by(ProcessingJob.created_at.desc())
        )
        .scalars()
        .all()
    )


def list_job_attempts(db: Session, job_id: str) -> list[JobAttempt]:
    return list(
        db.execute(
            select(JobAttempt)
            .where(JobAttempt.job_id == job_id)
            .order_by(JobAttempt.attempt_number.asc())
        )
        .scalars()
        .all()
    )


def create_job(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
    document_id: str | None = None,
    job_type: str = "ingestion",
    run_vision: bool = False,
    max_attempts: int = 3,
    checkpoint_json: dict[str, Any] | None = None,
) -> ProcessingJob:
    job = ProcessingJob(
        workspace_id=workspace_id,
        owner_id=owner_id,
        document_id=document_id,
        job_type=job_type,
        status="pending",
        stage="queued",
        progress_percent=0,
        run_vision=run_vision,
        attempts=0,
        max_attempts=max_attempts,
        checkpoint_json=dict(checkpoint_json or {}),
    )
    db.add(job)
    db.flush()
    return job


def recover_stale_jobs(db: Session, *, stale_seconds: int = 600) -> int:
    """Re-queue stale running jobs that still have attempts left; fail exhausted ones."""
    cutoff = _utcnow() - timedelta(seconds=stale_seconds)
    stale_jobs = (
        db.execute(
            select(ProcessingJob).where(
                ProcessingJob.status == "running",
                ProcessingJob.locked_at.is_not(None),
                ProcessingJob.locked_at < cutoff,
            )
        )
        .scalars()
        .all()
    )
    recovered = 0
    now = _utcnow()
    for job in stale_jobs:
        if job.attempts < job.max_attempts:
            job.status = "pending"
            job.error_code = "stale_worker_recovered"
            job.error_message = "Previous worker timed out; job returned to queue."
            job.error_retryable = True
        else:
            job.status = "failed"
            job.stage = "failed"
            job.error_code = "stale_timeout_exhausted"
            job.error_message = "Previous worker timed out after reaching max_attempts."
            job.error_retryable = False
            job.completed_at = now
        job.locked_by = None
        job.locked_at = None
        recovered += 1
    if recovered:
        db.flush()
    return recovered


def claim_next_pending_job(
    db: Session,
    *,
    worker_id: str,
    job_type: str | None = None,
    stale_seconds: int = 600,
) -> tuple[ProcessingJob, JobAttempt] | None:
    """Atomically claim the oldest pending job (uses SKIP LOCKED on PostgreSQL)."""
    recover_stale_jobs(db, stale_seconds=stale_seconds)

    stmt = select(ProcessingJob).where(ProcessingJob.status == "pending")
    if job_type is not None:
        stmt = stmt.where(ProcessingJob.job_type == job_type)
    stmt = stmt.order_by(ProcessingJob.created_at.asc()).limit(1)

    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)

    job = db.execute(stmt).scalar_one_or_none()
    if job is None:
        return None

    now = _utcnow()
    job.status = "running"
    job.attempts += 1
    job.locked_by = worker_id
    job.locked_at = now
    if job.started_at is None:
        job.started_at = now
    job.error_code = None
    job.error_message = None
    job.error_retryable = False

    attempt = JobAttempt(
        job_id=job.id,
        attempt_number=job.attempts,
        worker_id=worker_id,
        status="running",
        stage_reached=job.stage,
        started_at=now,
    )
    db.add(attempt)
    db.flush()
    return job, attempt


def update_job_progress(
    db: Session,
    job: ProcessingJob,
    *,
    stage: str,
    progress_percent: int,
    checkpoint_patch: dict[str, Any] | None = None,
) -> ProcessingJob:
    job.stage = stage
    job.progress_percent = max(0, min(100, progress_percent))
    job.locked_at = _utcnow()
    if checkpoint_patch:
        merged = dict(job.checkpoint_json or {})
        merged.update(checkpoint_patch)
        job.checkpoint_json = merged
    db.flush()
    return job


def mark_job_completed(
    db: Session,
    job: ProcessingJob,
    attempt: JobAttempt,
    *,
    checkpoint_patch: dict[str, Any] | None = None,
) -> ProcessingJob:
    now = _utcnow()
    if checkpoint_patch:
        merged = dict(job.checkpoint_json or {})
        merged.update(checkpoint_patch)
        job.checkpoint_json = merged
    job.status = "completed"
    job.stage = "completed"
    job.progress_percent = 100
    job.completed_at = now
    job.locked_by = None
    job.locked_at = None
    job.error_code = None
    job.error_message = None
    job.error_retryable = False

    attempt.status = "completed"
    attempt.stage_reached = "completed"
    attempt.finished_at = now
    db.flush()
    return job


def mark_job_failed(
    db: Session,
    job: ProcessingJob,
    attempt: JobAttempt,
    *,
    error_code: str,
    error_message: str,
    retryable: bool = False,
    stage_reached: str | None = None,
    checkpoint_patch: dict[str, Any] | None = None,
) -> ProcessingJob:
    """Persist failure details; re-queue ONLY transient failures under max_attempts."""
    now = _utcnow()
    if checkpoint_patch:
        merged = dict(job.checkpoint_json or {})
        merged.update(checkpoint_patch)
        job.checkpoint_json = merged

    reached = stage_reached or job.stage
    can_retry = retryable and (job.attempts < job.max_attempts)

    job.error_code = error_code
    job.error_message = error_message[:2000]
    job.error_retryable = retryable
    job.locked_by = None
    job.locked_at = None

    if can_retry:
        job.status = "pending"
    else:
        job.status = "failed"
        job.stage = "failed"
        job.completed_at = now

    attempt.status = "failed"
    attempt.stage_reached = reached
    attempt.error_code = error_code
    attempt.error_message = error_message[:2000]
    attempt.retryable = retryable
    attempt.finished_at = now
    db.flush()
    return job


def reset_job_for_manual_retry(db: Session, job: ProcessingJob) -> ProcessingJob:
    """Reset a failed job back to pending while keeping its saved checkpoint_json."""
    job.status = "pending"
    job.error_code = None
    job.error_message = None
    job.error_retryable = False
    job.locked_by = None
    job.locked_at = None
    job.completed_at = None
    if job.attempts >= job.max_attempts:
        job.max_attempts = job.attempts + 1
    db.flush()
    return job
