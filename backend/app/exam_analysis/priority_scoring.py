"""Transparent priority scoring for historical questions and course topics."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from backend.app.exam_analysis.question_mapping import MappedPaperQuestion
from backend.app.models.topic import Topic


@dataclass(frozen=True)
class RankedQuestionDraft:
    source_kind: str  # historical | practice_generated
    priority_tier: str  # high | medium | low
    priority_score: float
    question_text: str
    topic_id: str | None
    topic_name: str | None
    distinct_paper_count: int = 0
    years_seen: list[int] = field(default_factory=list)
    avg_marks: float | None = None
    evidence: list[dict[str, Any]] = field(default_factory=list)
    reason: str = ""


def _recency_bonus(years_seen: Sequence[int], current_year: int) -> float:
    if not years_seen:
        return 0.0
    newest = max(years_seen)
    age = max(0, current_year - newest)
    if age <= 1:
        return 6.0
    if age == 2:
        return 4.5
    if age == 3:
        return 3.0
    if age <= 5:
        return 1.5
    return 0.5


def _tier_from_score(score: float, distinct_papers: int) -> str:
    if distinct_papers >= 2 or score >= 18.0:
        return "high"
    if score >= 10.0:
        return "medium"
    return "low"


def score_historical_questions(
    mapped_questions: Sequence[MappedPaperQuestion],
    topics_by_id: Mapping[str, Topic],
    *,
    current_year: int | None = None,
) -> list[RankedQuestionDraft]:
    """Rank recurring questions by DISTINCT papers (never photo count), recency, and marks."""
    if not mapped_questions:
        return []
    year_now = current_year or datetime.now(timezone.utc).year

    # Group by canonical topic when matched, else by normalized question text
    clusters: dict[str, list[MappedPaperQuestion]] = {}
    for mq in mapped_questions:
        key = f"topic:{mq.topic_id}" if mq.topic_id else f"text:{mq.question.normalized_text[:120]}"
        clusters.setdefault(key, []).append(mq)

    drafts: list[RankedQuestionDraft] = []
    for _ckey, items in clusters.items():
        distinct_papers = sorted({i.question.paper_key for i in items})
        paper_count = len(distinct_papers)
        years_seen = sorted({i.question.exam_year for i in items if i.question.exam_year is not None})
        marks_vals = [i.question.marks for i in items if i.question.marks is not None]
        avg_marks = round(sum(marks_vals) / len(marks_vals), 2) if marks_vals else None

        topic_id = items[0].topic_id
        topic = topics_by_id.get(topic_id) if topic_id else None
        topic_name = topic.name if topic is not None else items[0].topic_name

        # Pick the most recent / clearest representative question wording
        representative = max(
            items,
            key=lambda i: (
                i.question.exam_year or 0,
                i.question.marks or 0.0,
                len(i.question.question_text),
            ),
        )

        score = paper_count * 10.0
        recency = _recency_bonus(years_seen, year_now)
        marks_bonus = min((avg_marks or 0.0) * 0.5, 8.0)
        syllabus_bonus = 3.0 if (topic is not None and topic.from_syllabus) else 0.0
        coverage_bonus = 1.0 if (topic is not None and topic.coverage_status == "COVERED") else 0.0
        score = round(score + recency + marks_bonus + syllabus_bonus + coverage_bonus, 2)
        tier = _tier_from_score(score, paper_count)

        evidence = [
            {
                "paper_key": i.question.paper_key,
                "paper_label": i.question.paper_label,
                "exam_year": i.question.exam_year,
                "question_number": i.question.question_number,
                "subpart": i.question.subpart,
                "marks": i.question.marks,
                "page_start": i.question.page_start,
                "page_end": i.question.page_end,
                "question_text": i.question.question_text,
            }
            for i in items
        ]

        reason_parts = [f"Appeared in {paper_count} distinct past paper(s)"]
        if years_seen:
            reason_parts.append(f"years: {', '.join(str(y) for y in years_seen)}")
        if avg_marks is not None:
            reason_parts.append(f"avg marks: {avg_marks:g}")
        if topic is not None and topic.from_syllabus:
            reason_parts.append("on syllabus")

        drafts.append(
            RankedQuestionDraft(
                source_kind="historical",
                priority_tier=tier,
                priority_score=score,
                question_text=representative.question.question_text,
                topic_id=topic_id,
                topic_name=topic_name,
                distinct_paper_count=paper_count,
                years_seen=years_seen,
                avg_marks=avg_marks,
                evidence=evidence,
                reason="; ".join(reason_parts) + ".",
            )
        )

    drafts.sort(
        key=lambda d: (-d.priority_score, -d.distinct_paper_count, (d.topic_name or "").lower())
    )
    return drafts
