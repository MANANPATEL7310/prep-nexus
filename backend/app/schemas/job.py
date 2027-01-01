"""Pydantic schemas for background processing jobs and attempts."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ProcessDocumentRequest(BaseModel):
    """Manual request to enqueue or reprocess a document."""

    run_vision: bool | None = Field(
        default=None,
        description="Override server INGESTION_RUN_VISION default (False in local dev).",
    )


class JobAttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    attempt_number: int
    worker_id: str | None = None
    status: str
    stage_reached: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False
    started_at: datetime
    finished_at: datetime | None = None


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    workspace_id: str
    document_id: str | None = None
    job_type: str
    status: str
    stage: str
    progress_percent: int
    run_vision: bool
    attempts: int
    max_attempts: int
    checkpoint_json: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None
    error_retryable: bool = False
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class JobDetailResponse(JobResponse):
    attempt_history: list[JobAttemptResponse] = Field(default_factory=list)


class JobListResponse(BaseModel):
    jobs: list[JobResponse]
    total: int
