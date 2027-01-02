"""Assemble ranked historical questions and clearly labeled generated practice questions."""

from collections.abc import Mapping, Sequence
from pathlib import Path

from sqlalchemy.orm import Session

from backend.app.core.logging import get_logger
from backend.app.exam_analysis.priority_scoring import RankedQuestionDraft
from backend.app.models.topic import Topic
from backend.app.providers.ai_gateway import AIGateway
from backend.app.schemas.inference import ChatMessage

logger = get_logger(__name__)

_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "questions.md"


def _deterministic_practice_question(topic: Topic) -> str:
    if topic.coverage_status == "VISUAL_ONLY":
        return (
            f"Explain the diagram or table for '{topic.name}', describing its main components, "
            "flow, and exam-relevant takeaways."
        )
    if topic.coverage_status == "THIN":
        return f"Briefly define '{topic.name}' and outline its key purpose based on your course notes."
    return (
        f"Explain '{topic.name}' in detail, covering its core mechanism, key steps or properties, "
        "and a relevant example."
    )


def _llm_practice_question(
    topic: Topic,
    evidence_excerpt: str,
    *,
    ai_gateway: AIGateway,
    db: Session | None,
    owner_id: str | None,
    workspace_id: str | None,
) -> str:
    system_prompt = _PROMPT_PATH.read_text(encoding="utf-8").strip()
    user_msg = f"Topic: {topic.name}\nSource Excerpt:\n{evidence_excerpt[:1200]}"
    res = ai_gateway.generate_text(
        [
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=user_msg),
        ],
        task_type="practice_question",
        prefer_groq=True,
        max_tokens=512,  # reasoning models like openai/gpt-oss-20b need headroom for final content
        temperature=0.3,
        db=db,
        owner_id=owner_id,
        workspace_id=workspace_id,
    )
    cleaned = res.content.strip().strip('"').strip()
    if not cleaned:
        raise ValueError("Empty practice question generated.")
    return cleaned


def build_practice_questions(
    topics: Sequence[Topic],
    *,
    historical_drafts: Sequence[RankedQuestionDraft],
    topic_excerpts: Mapping[str, str] | None = None,
    max_practice_questions: int = 10,
    use_llm: bool = False,
    ai_gateway: AIGateway | None = None,
    db: Session | None = None,
    owner_id: str | None = None,
    workspace_id: str | None = None,
) -> list[RankedQuestionDraft]:
    """Generate explicitly labeled practice questions prioritizing uncovered syllabus/course topics."""
    if max_practice_questions <= 0 or not topics:
        return []

    seen_topic_ids = {d.topic_id for d in historical_drafts if d.topic_id is not None}
    # Prefer syllabus topics with solid/visual content not already covered by historical questions
    eligible = [t for t in topics if t.coverage_status != "MISSING"]
    if not eligible:
        return []

    def _priority_key(t: Topic) -> tuple[int, int, int, int, str]:
        not_in_papers = 0 if t.id not in seen_topic_ids else 1
        syllabus_rank = 0 if t.from_syllabus else 1
        cov_rank = {"COVERED": 0, "VISUAL_ONLY": 1, "THIN": 2}.get(t.coverage_status, 3)
        return (not_in_papers, syllabus_rank, cov_rank, -t.meaningful_word_count, t.name.lower())

    ordered = sorted(eligible, key=_priority_key)[:max_practice_questions]
    excerpts = topic_excerpts or {}
    results: list[RankedQuestionDraft] = []

    for topic in ordered:
        excerpt = excerpts.get(topic.id, "")
        q_text = ""
        used_llm = False
        if use_llm and ai_gateway is not None and excerpt:
            try:
                q_text = _llm_practice_question(
                    topic,
                    excerpt,
                    ai_gateway=ai_gateway,
                    db=db,
                    owner_id=owner_id,
                    workspace_id=workspace_id,
                )
                used_llm = True
            except Exception as exc:
                logger.warning(
                    "LLM practice question failed for topic='%s': %s; falling back to template.",
                    topic.name,
                    type(exc).__name__,
                )
        if not q_text:
            q_text = _deterministic_practice_question(topic)

        base_score = 12.0 if topic.from_syllabus else 8.0
        if topic.coverage_status == "COVERED":
            base_score += 3.0
        elif topic.coverage_status == "VISUAL_ONLY":
            base_score += 2.0
        if topic.id not in seen_topic_ids:
            base_score += 2.0
        tier = "high" if base_score >= 16.0 else ("medium" if base_score >= 10.0 else "low")

        reason_bits = [
            "Generated practice question (not from a past paper)",
            f"coverage: {topic.coverage_status}",
        ]
        if topic.from_syllabus:
            reason_bits.append("on syllabus")
        if topic.id not in seen_topic_ids and historical_drafts:
            reason_bits.append("not yet seen in uploaded past papers")
        if not historical_drafts:
            reason_bits.append("no past papers uploaded yet")
        if used_llm:
            reason_bits.append("phrased by LLM")

        results.append(
            RankedQuestionDraft(
                source_kind="practice_generated",
                priority_tier=tier,
                priority_score=round(base_score, 2),
                question_text=q_text,
                topic_id=topic.id,
                topic_name=topic.name,
                distinct_paper_count=0,
                years_seen=[],
                avg_marks=None,
                evidence=[],
                reason="; ".join(reason_bits) + ".",
            )
        )

    results.sort(key=lambda d: (-d.priority_score, (d.topic_name or "").lower()))
    return results
