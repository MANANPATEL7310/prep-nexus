"""Pydantic schemas for private document uploads, downloads, exam ordering, and quota."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DocumentRole = Literal["faculty_material", "past_paper", "syllabus"]
DocumentStatus = Literal["pending_upload", "uploaded", "failed", "deleted"]


class UploadUrlRequest(BaseModel):
    """Request to reserve quota and receive a presigned R2 PUT URL."""

    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=120)
    size_bytes: int = Field(gt=0)
    role: DocumentRole = "faculty_material"
    sha256: str | None = Field(default=None, min_length=64, max_length=64)
    exam_year: int | None = Field(default=None, ge=1990, le=2100)
    exam_type: str | None = Field(default=None, max_length=80)
    paper_group_id: str | None = Field(default=None, max_length=36)
    page_order: int | None = Field(default=None, ge=1, le=200)


class UploadUrlResponse(BaseModel):
    """Presigned upload ticket returned after atomic quota reservation."""

    document_id: str
    object_key: str
    upload_url: str
    expires_in_seconds: int
    reserved_bytes: int
    storage_warning: bool = False
    usage_bytes: int
    limit_bytes: int


class DocumentOut(BaseModel):
    """Document metadata representation."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    workspace_id: str
    owner_id: str
    filename: str
    file_type: str
    mime_type: str
    role: str
    status: str
    object_key: str
    size_bytes: int
    sha256: str | None = None
    exam_year: int | None = None
    exam_type: str | None = None
    paper_group_id: str | None = None
    page_order: int | None = None
    created_at: datetime
    updated_at: datetime


class DownloadUrlResponse(BaseModel):
    """Short-lived owner-only signed download URL."""

    document_id: str
    filename: str
    download_url: str
    expires_in_seconds: int


class ReorderPaperPagesRequest(BaseModel):
    """Ordered list of document IDs belonging to one past-exam paper group."""

    model_config = ConfigDict(extra="forbid")

    paper_group_id: str = Field(min_length=1, max_length=36)
    ordered_document_ids: list[str] = Field(min_length=1)


class StorageUsageOut(BaseModel):
    """Global R2 quota status across committed and active reserved bytes."""

    committed_bytes: int
    reserved_bytes: int
    total_bytes: int
    warn_bytes: int
    limit_bytes: int
    warning_active: bool
    uploads_blocked: bool
