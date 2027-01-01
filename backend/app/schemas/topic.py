"""Pydantic schemas for topic hierarchy, aliases, source links, and coverage summaries."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CoverageStatus = Literal["COVERED", "THIN", "VISUAL_ONLY", "MISSING"]


class KnowledgeBuildRequest(BaseModel):
    use_llm: bool | None = Field(
        default=None,
        description="Enable optional LLM normalization for ambiguous topic pairs (default False).",
    )
    min_covered_words: int | None = Field(
        default=None,
        ge=10,
        le=1000,
        description="Minimum meaningful words heuristic for COVERED status (default 60).",
    )
    run_indexing: bool = Field(
        default=True,
        description="Run Phase 7 chunking/embedding before organizing topics.",
    )


class TopicSourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    document_id: str
    filename: str | None = None
    chunk_id: str | None = None
    ir_element_id: str | None = None
    page_number: int | None = None
    source_type: str
    asset_key: str | None = None
    relevance_score: float = 1.0
    match_reason: str | None = None


class TopicOut(BaseModel):
    id: str
    workspace_id: str
    name: str
    unit_name: str | None = None
    unit_number: int | None = None
    display_order: int = 0
    from_syllabus: bool = False
    aliases: list[str] = Field(default_factory=list)
    coverage_status: CoverageStatus
    meaningful_word_count: int = 0
    visual_count: int = 0
    table_count: int = 0
    coverage_reason: str = ""
    sources: list[TopicSourceOut] = Field(default_factory=list)


class UnitGroupOut(BaseModel):
    unit_number: int | None = None
    unit_name: str
    topics: list[TopicOut] = Field(default_factory=list)


class CoverageSummaryOut(BaseModel):
    total_topics: int = 0
    covered: int = 0
    thin: int = 0
    visual_only: int = 0
    missing: int = 0
    min_covered_words: int = 60
    note: str = (
        "Word count is an initial coverage heuristic, not a guarantee of conceptual completeness."
    )


class TopicListResponse(BaseModel):
    workspace_id: str
    has_syllabus: bool = False
    coverage_summary: CoverageSummaryOut
    units: list[UnitGroupOut] = Field(default_factory=list)


class KnowledgeBuildResponse(TopicListResponse):
    indexed_documents: int = 0
    embedded_chunks: int = 0
    reused_chunks: int = 0
    llm_pairs_checked: int = 0
    cached_pairs_reused: int = 0
