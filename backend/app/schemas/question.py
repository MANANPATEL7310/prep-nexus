"""Pydantic schemas separating historical past-paper questions from generated practice questions."""

from typing import Any, Literal

from pydantic import BaseModel, Field

QuestionSourceKind = Literal["historical", "practice_generated"]
PriorityTier = Literal["high", "medium", "low"]


class ExamAnalysisRequest(BaseModel):
    use_llm: bool = Field(
        default=False,
        description="Use optional Groq/Modal LLM to phrase practice questions from course evidence.",
    )
    max_practice_questions: int = Field(
        default=10,
        ge=0,
        le=30,
        description="Maximum newly generated practice questions (clearly labeled).",
    )


class PaperQuestionOut(BaseModel):
    id: str
    paper_key: str
    paper_label: str
    exam_year: int | None = None
    exam_type: str | None = None
    question_number: str
    subpart: str | None = None
    question_text: str
    marks: float | None = None
    page_start: int | None = None
    page_end: int | None = None
    source_document_ids: list[str] = Field(default_factory=list)
    topic_id: str | None = None
    match_confidence: float | None = None
    match_reason: str | None = None


class ImportantQuestionOut(BaseModel):
    id: str
    rank: int
    source_kind: QuestionSourceKind
    priority_tier: PriorityTier
    priority_score: float
    question_text: str
    topic_id: str | None = None
    topic_name: str | None = None
    distinct_paper_count: int = 0
    years_seen: list[int] = Field(default_factory=list)
    avg_marks: float | None = None
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    reason: str = ""


class QuestionListResponse(BaseModel):
    workspace_id: str
    has_past_papers: bool = False
    distinct_paper_count: int = 0
    historical_questions: list[ImportantQuestionOut] = Field(default_factory=list)
    practice_questions: list[ImportantQuestionOut] = Field(default_factory=list)
    extracted_paper_questions: list[PaperQuestionOut] = Field(default_factory=list)
    note: str = (
        "Historical exam questions are grounded directly in uploaded past papers; "
        "newly generated practice questions are explicitly labeled 'practice_generated'."
    )
