"""Concept-mode study guide section generator with STRICT grounding and offline deterministic mode."""

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any

from sqlalchemy.orm import Session

from backend.app.generation.content_planner import PlannedSection
from backend.app.providers.ai_gateway import AIGateway
from backend.app.schemas.inference import ChatMessage

_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "concepts.md"

_PATH_LEAK_RE = re.compile(
    r"`?\bworkspaces/[^\s`)\],;]+`?|(?:\.\.\./)?[a-f0-9]{24,64}\.png`?|\bR2\s+key(?:\s+path)?\b",
    re.IGNORECASE,
)
_JARGON_RE = re.compile(r"\b(?:VISUAL_ONLY|MISSING_PLACEHOLDER)\b|\bGeneral\s+unit\b", re.IGNORECASE)


def sanitize_student_markdown(text: str) -> str:
    """Remove accidental internal storage paths, hashes, or system enum jargon from student text."""
    cleaned = _PATH_LEAK_RE.sub("the lecture diagram", text)
    cleaned = _JARGON_RE.sub("the lecture material", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()

MISSING_PLACEHOLDER_TEMPLATE = (
    "### {topic_name}\n\n"
    "> **[Missing from uploaded material]** No faculty notes, slides, diagrams, or tables "
    "were found for **{topic_name}**. Upload relevant course material to complete this section.\n"
)


@dataclass(frozen=True)
class GeneratedSectionContent:
    section_kind: str  # concept | qa | missing_placeholder
    content_markdown: str
    tokens_used: int = 0
    qa_items: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _deterministic_concept_markdown(section: PlannedSection) -> str:
    lines: list[str] = []
    if section.coverage_status == "THIN":
        lines.append(
            "> **Limited source coverage:** Only limited material was found for this topic "
            f"({section.coverage_reason})."
        )
        lines.append("")
    elif section.coverage_status == "VISUAL_ONLY":
        lines.append(
            "> **Visual-based coverage:** This section relies primarily on extracted diagram/table "
            "material and visual analysis."
        )
        lines.append("")

    lines.append("### Overview")
    if section.evidence_sources:
        first = section.evidence_sources[0]
        preview = first.text.splitlines()[0][:240]
        lines.append(f"{preview} [Source {first.source_number}]")
    else:
        lines.append(f"Grounded notes for **{section.topic_name}**.")

    lines.append("")
    lines.append("### Core Explanation")
    for src in section.evidence_sources:
        lines.append(f"{src.text} [Source {src.source_number}]")
        lines.append("")

    lines.append("### Key Points & Exam Tips")
    if section.past_paper_questions:
        lines.append(
            f"- Appeared in uploaded past paper(s) ({len(section.past_paper_questions)} reference(s))."
        )
    lines.append(
        f"- Revise cited source(s): {', '.join(f'[Source {s.source_number}]' for s in section.evidence_sources)}."
    )
    if section.linked_asset_keys:
        lines.append(
            f"- Study {len(section.linked_asset_keys)} linked original diagram(s)/figure(s) alongside these notes."
        )
    return "\n".join(lines).strip()


def generate_concept_section(
    section: PlannedSection,
    *,
    grounding_mode: str = "strict",
    use_llm: bool = True,
    ai_gateway: AIGateway | None = None,
    db: Session | None = None,
    owner_id: str | None = None,
    workspace_id: str | None = None,
) -> GeneratedSectionContent:
    """Generate one Concept-mode section strictly grounded in the planned evidence packet."""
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
        return GeneratedSectionContent(
            section_kind="concept",
            content_markdown=_deterministic_concept_markdown(section),
            tokens_used=0,
            warnings=warnings,
        )

    system_prompt = _PROMPT_PATH.read_text(encoding="utf-8").strip()
    note_hint = ""
    if section.coverage_status == "THIN":
        note_hint = "Note: Source notes are brief; stay strictly grounded in what is provided.\n"
    elif section.coverage_status == "VISUAL_ONLY":
        note_hint = "Note: This topic is primarily illustrated by diagrams/figures in the slides.\n"
    unit_hint = (
        f"Section Group: {section.unit_name}\n"
        if section.unit_name and section.unit_name.lower() != "general"
        else ""
    )
    user_prompt = (
        f"Topic: {section.topic_name}\n"
        f"{unit_hint}"
        f"{note_hint}\n"
        f"Evidence:\n{section.evidence_markdown}"
    )
    res = ai_gateway.generate_text(
        [
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=user_prompt),
        ],
        task_type="guide_concept",
        prefer_groq=False,
        max_tokens=950,
        temperature=0.2,
        db=db,
        owner_id=owner_id,
        workspace_id=workspace_id,
    )
    content = sanitize_student_markdown(res.content)
    if section.coverage_status == "THIN" and "limited" not in content.lower():
        content = (
            "> **Limited source coverage:** Grounded strictly in the brief notes provided.\n\n"
            + content
        )
    elif section.coverage_status == "VISUAL_ONLY" and "visual" not in content.lower():
        content = (
            "> **Visual-based coverage:** Grounded in the accompanying lecture diagram(s).\n\n"
            + content
        )

    return GeneratedSectionContent(
        section_kind="concept",
        content_markdown=content,
        tokens_used=res.input_tokens + res.output_tokens,
        warnings=warnings,
    )
