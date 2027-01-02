"""Q&A-mode study guide section generator with STRICT grounding and past-paper prioritization."""

from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from backend.app.generation.concept_generator import (
    MISSING_PLACEHOLDER_TEMPLATE,
    GeneratedSectionContent,
    sanitize_student_markdown,
)
from backend.app.generation.content_planner import PlannedSection
from backend.app.providers.ai_gateway import AIGateway
from backend.app.schemas.inference import ChatMessage

_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "qa.md"


def _deterministic_qa(section: PlannedSection) -> tuple[str, list[dict[str, Any]]]:
    qa_items: list[dict[str, Any]] = []
    lines: list[str] = []

    if section.coverage_status == "THIN":
        lines.append(
            "> **Limited source coverage:** Answers below use only the limited evidence available."
        )
        lines.append("")
    elif section.coverage_status == "VISUAL_ONLY":
        lines.append(
            "> **Visual-based coverage:** Answers below are grounded in extracted diagram/table material."
        )
        lines.append("")

    answer_body = "\n\n".join(
        f"{src.text} [Source {src.source_number}]" for src in section.evidence_sources
    )
    marking_points = [
        f"Reference key detail from [Source {src.source_number}] ({src.citation_label})."
        for src in section.evidence_sources[:4]
    ]

    if section.past_paper_questions:
        for idx, pq in enumerate(section.past_paper_questions[:3], start=1):
            q_text = str(pq["question_text"]).strip()
            paper_lbl = str(pq.get("paper_label") or "Past Paper")
            qa_items.append(
                {
                    "label": "Past Paper",
                    "paper_label": paper_lbl,
                    "question": q_text,
                    "model_answer": answer_body,
                    "marking_points": marking_points,
                }
            )
            lines.append(f"#### Q{idx}. {q_text} [Past Paper: {paper_lbl}]")
            lines.append(f"**Model Answer:**\n\n{answer_body}")
            lines.append("\n**Key Marking Points:**")
            lines.extend(f"- {mp}" for mp in marking_points)
            lines.append("")
    else:
        q_text = (
            f"Explain the diagram or table for '{section.topic_name}' and its key takeaways."
            if section.coverage_status == "VISUAL_ONLY"
            else f"Explain '{section.topic_name}' using key details from the course material."
        )
        qa_items.append(
            {
                "label": "Practice Question",
                "paper_label": None,
                "question": q_text,
                "model_answer": answer_body,
                "marking_points": marking_points,
            }
        )
        lines.append(f"#### Q1. {q_text} [Practice Question]")
        lines.append(f"**Model Answer:**\n\n{answer_body}")
        lines.append("\n**Key Marking Points:**")
        lines.extend(f"- {mp}" for mp in marking_points)

    return "\n".join(lines).strip(), qa_items


def generate_qa_section(
    section: PlannedSection,
    *,
    grounding_mode: str = "strict",
    use_llm: bool = True,
    ai_gateway: AIGateway | None = None,
    db: Session | None = None,
    owner_id: str | None = None,
    workspace_id: str | None = None,
) -> GeneratedSectionContent:
    """Generate one Q&A-mode section strictly grounded in the planned evidence packet."""
    if section.coverage_status == "MISSING" or not section.evidence_sources:
        if grounding_mode == "strict":
            return GeneratedSectionContent(
                section_kind="missing_placeholder",
                content_markdown=MISSING_PLACEHOLDER_TEMPLATE.format(topic_name=section.topic_name),
                warnings=["missing_source_material"],
            )

    warnings = list(section.warnings)
    if section.coverage_status == "THIN":
        warnings.append("limited_source_coverage")
    elif section.coverage_status == "VISUAL_ONLY":
        warnings.append("visual_only_coverage")

    if not use_llm or ai_gateway is None:
        md, qa_items = _deterministic_qa(section)
        return GeneratedSectionContent(
            section_kind="qa",
            content_markdown=md,
            tokens_used=0,
            qa_items=qa_items,
            warnings=warnings,
        )

    system_prompt = _PROMPT_PATH.read_text(encoding="utf-8").strip()
    past_q_block = (
        "\n".join(
            f"- [{pq.get('paper_label', 'Past Paper')}] {pq['question_text']}"
            for pq in section.past_paper_questions[:4]
        )
        if section.past_paper_questions
        else "(No uploaded past-paper questions matched this topic — label generated items [Practice Question].)"
    )
    note_hint = ""
    if section.coverage_status == "THIN":
        note_hint = "Note: Source notes are brief; stay strictly grounded in what is provided.\n"
    elif section.coverage_status == "VISUAL_ONLY":
        note_hint = "Note: This topic is primarily illustrated by diagrams/figures in the slides.\n"
    user_prompt = (
        f"Topic: {section.topic_name}\n"
        f"{note_hint}\n"
        f"Past-paper questions:\n{past_q_block}\n\n"
        f"Evidence:\n{section.evidence_markdown}"
    )
    res = ai_gateway.generate_text(
        [
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=user_prompt),
        ],
        task_type="guide_qa",
        prefer_groq=False,
        max_tokens=1050,
        temperature=0.2,
        db=db,
        owner_id=owner_id,
        workspace_id=workspace_id,
    )
    content = sanitize_student_markdown(res.content)
    if section.coverage_status == "THIN" and "limited" not in content.lower():
        content = (
            "> **Limited source coverage:** Grounded strictly in the limited notes provided.\n\n"
            + content
        )
    return GeneratedSectionContent(
        section_kind="qa",
        content_markdown=content,
        tokens_used=res.input_tokens + res.output_tokens,
        qa_items=[{"label": "LLM Formatted", "raw_markdown": content}],
        warnings=warnings,
    )
