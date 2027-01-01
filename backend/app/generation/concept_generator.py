"""Concept-mode study guide section generator with STRICT grounding and offline deterministic mode."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from backend.app.generation.content_planner import PlannedSection
from backend.app.providers.ai_gateway import AIGateway
from backend.app.schemas.inference import ChatMessage

_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "concepts.md"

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
    user_prompt = (
        f"Topic: {section.topic_name}\n"
        f"Unit: {section.unit_name or 'General'}\n"
        f"Coverage status: {section.coverage_status}\n"
        f"Grounding mode: {grounding_mode.upper()}\n\n"
        f"Evidence:\n{section.evidence_markdown}"
    )
    res = ai_gateway.generate_text(
        [
            ChatMessage(role="system", content=system_prompt),
            ChatMessage(role="user", content=user_prompt),
        ],
        task_type="guide_concept",
        prefer_groq=False,
        max_tokens=1400,
        temperature=0.2,
        db=db,
        owner_id=owner_id,
        workspace_id=workspace_id,
    )
    content = res.content.strip()
    if section.coverage_status == "THIN" and "limited" not in content.lower():
        content = (
            "> **Limited source coverage:** Grounded strictly in the sparse notes provided.\n\n"
            + content
        )
    elif section.coverage_status == "VISUAL_ONLY" and "visual" not in content.lower():
        content = (
            "> **Visual-based coverage:** Grounded in extracted diagrams/tables and visual analysis.\n\n"
            + content
        )

    return GeneratedSectionContent(
        section_kind="concept",
        content_markdown=content,
        tokens_used=res.input_tokens + res.output_tokens,
        warnings=warnings,
    )
