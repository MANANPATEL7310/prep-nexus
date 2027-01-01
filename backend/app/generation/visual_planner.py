"""Deterministic visual planning: reuse original R2 figures first, Mermaid only when missing and helpful."""

import re

from backend.app.generation.content_planner import PlannedSection
from backend.app.schemas.generation import VisualPlanItem

_PROCESS_CUE_RE = re.compile(
    r"\b(handshake|workflow|pipeline|architecture|lifecycle|steps?|process|flow|"
    r"protocol|sequence|state|transition|algorithm|phases?|layers?)\b",
    re.IGNORECASE,
)


def _extract_step_labels(text: str, limit: int = 5) -> list[str]:
    """Extract short step labels from evidence lines for a clean Mermaid flowchart."""
    candidates: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip(" -*•\t")
        if not line or line.startswith("[Source") or line.startswith("|") or line.startswith("```"):
            continue
        short = re.sub(r"[^a-zA-Z0-9\s\-/]", "", line).strip()
        words = short.split()
        if 2 <= len(words) <= 7:
            candidates.append(" ".join(words))
        if len(candidates) >= limit:
            break
    return candidates


def _build_mermaid_spec(topic_name: str, evidence_text: str) -> str:
    safe_topic = re.sub(r'["\[\]]', "", topic_name)[:48]
    if "handshake" in topic_name.lower() or ("syn" in evidence_text.lower() and "ack" in evidence_text.lower()):
        return (
            "sequenceDiagram\n"
            "    participant C as Client\n"
            "    participant S as Server\n"
            "    C->>S: SYN\n"
            "    S-->>C: SYN-ACK\n"
            "    C->>S: ACK"
        )
    steps = _extract_step_labels(evidence_text, limit=5)
    if len(steps) >= 2:
        lines = ["flowchart TD"]
        for idx, step in enumerate(steps, start=1):
            label = re.sub(r'["\[\]]', "", step)[:42]
            lines.append(f'    S{idx}["{label}"]')
            if idx > 1:
                lines.append(f"    S{idx - 1} --> S{idx}")
        return "\n".join(lines)
    return (
        "flowchart TD\n"
        f'    A["{safe_topic}"] --> B["Core Mechanism"]\n'
        '    B --> C["Exam Takeaways"]'
    )


def build_visual_plan(section: PlannedSection) -> list[VisualPlanItem]:
    """Choose original extracted figures first, then optional Mermaid/table plans, else none."""
    if section.coverage_status == "MISSING":
        return []

    items: list[VisualPlanItem] = []

    # 1. Reuse ALL unique original R2 figures attached to this topic section
    seen_keys: set[str] = set()
    for src in section.evidence_sources:
        if src.asset_key and src.asset_key not in seen_keys:
            seen_keys.add(src.asset_key)
            items.append(
                VisualPlanItem(
                    visual_type="original_figure",
                    title=f"{section.topic_name} — Original Figure ({src.citation_label})",
                    asset_key=src.asset_key,
                    rationale="Reused original diagram/figure extracted from uploaded course material.",
                    source_citation=src.citation_label,
                )
            )

    # 2. If structured tables already exist in the evidence, mark table visual aid
    if section.has_tables:
        first_table = next(
            (src for src in section.evidence_sources if src.element_type == "table"),
            None,
        )
        items.append(
            VisualPlanItem(
                visual_type="table",
                title=f"{section.topic_name} — Reference Table",
                table_markdown=first_table.text if first_table else None,
                rationale="Structured table preserved directly from uploaded course material.",
                source_citation=first_table.citation_label if first_table else None,
            )
        )

    # 3. Only plan a Mermaid diagram if NO original figure exists AND content describes a flow/process
    if not section.linked_asset_keys and _PROCESS_CUE_RE.search(
        f"{section.topic_name} {section.evidence_markdown[:600]}"
    ):
        items.append(
            VisualPlanItem(
                visual_type="mermaid_diagram",
                title=f"{section.topic_name} — Concept Flow Diagram",
                mermaid_spec=_build_mermaid_spec(section.topic_name, section.evidence_markdown),
                rationale="No original figure found; generated structured Mermaid plan for Phase 11 rendering.",
            )
        )

    return items
