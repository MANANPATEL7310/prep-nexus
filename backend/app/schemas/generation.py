"""Pydantic schemas for study guide generation requests, visual plans, and structured outputs."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

GuideMode = Literal["concept", "qa"]
GroundingMode = Literal["strict", "supplemented"]
VisualType = Literal["original_figure", "mermaid_diagram", "table", "none"]


class GenerateGuideRequest(BaseModel):
    title: str | None = Field(default=None, max_length=240)
    mode: GuideMode = "concept"
    grounding_mode: GroundingMode = "strict"
    topic_ids: list[str] | None = Field(
        default=None,
        description="Optional subset of topic IDs; defaults to all topics in the workspace.",
    )
    use_llm: bool = Field(
        default=True,
        description="True uses AIGateway (Qwen3.5-9B / Groq); False runs deterministic dry-run.",
    )
    token_budget: int | None = Field(default=None, ge=1000, le=500000)


class VisualPlanItem(BaseModel):
    visual_type: VisualType
    title: str
    asset_key: str | None = None
    mermaid_spec: str | None = None
    table_markdown: str | None = None
    rationale: str = ""
    source_citation: str | None = None


class GenerateGuideAcceptedResponse(BaseModel):
    guide_id: str
    job_id: str
    workspace_id: str
    mode: GuideMode
    grounding_mode: GroundingMode
    status: str
    planned_sections: int


class GuideSectionOut(BaseModel):
    id: str
    section_order: int
    unit_number: int | None = None
    unit_name: str | None = None
    topic_id: str | None = None
    topic_name: str
    coverage_status: str
    section_kind: str
    content_markdown: str
    citations: list[dict[str, Any]] = Field(default_factory=list)
    visual_plan: list[dict[str, Any]] = Field(default_factory=list)
    qa_items: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    cache_hit: bool = False
    tokens_used: int = 0


class StudyGuideSummaryOut(BaseModel):
    id: str
    workspace_id: str
    job_id: str | None = None
    title: str
    mode: str
    grounding_mode: str
    version: int
    status: str
    use_llm: bool
    tokens_used: int
    token_budget: int
    validation_report: dict[str, Any] = Field(default_factory=dict)
    export_keys: dict[str, str] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class StudyGuideDetailOut(StudyGuideSummaryOut):
    sections: list[GuideSectionOut] = Field(default_factory=list)
