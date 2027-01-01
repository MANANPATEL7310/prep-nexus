"""Pydantic schemas for student profiles and subject workspaces."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ProfileOut(BaseModel):
    """Verified student profile returned by /api/v1/auth/me."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str | None = None
    display_name: str | None = None
    avatar_url: str | None = None
    auth_provider: str
    created_at: datetime
    updated_at: datetime


class WorkspaceCreate(BaseModel):
    """Payload to create a new subject workspace."""

    model_config = ConfigDict(extra="forbid")

    subject_name: str = Field(min_length=1, max_length=200)
    university_name: str | None = Field(default=None, max_length=200)
    semester: str | None = Field(default=None, max_length=50)
    exam_type: str | None = Field(default=None, max_length=80)
    preferences: dict[str, Any] = Field(default_factory=dict)


class WorkspaceUpdate(BaseModel):
    """Partial update payload for a student's own workspace."""

    model_config = ConfigDict(extra="forbid")

    subject_name: str | None = Field(default=None, min_length=1, max_length=200)
    university_name: str | None = Field(default=None, max_length=200)
    semester: str | None = Field(default=None, max_length=50)
    exam_type: str | None = Field(default=None, max_length=80)
    preferences: dict[str, Any] | None = None


class WorkspaceOut(BaseModel):
    """Workspace response representation."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    owner_id: str
    subject_name: str
    university_name: str | None = None
    semester: str | None = None
    exam_type: str | None = None
    preferences: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
