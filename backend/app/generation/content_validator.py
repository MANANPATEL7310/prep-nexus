"""Strict validator verifying topic coverage, citation bounds, visual references, and grounding."""

from collections.abc import Sequence
from dataclasses import dataclass, field
import hashlib
import re
from typing import Any

from backend.app.generation.content_planner import PlannedSection

_SOURCE_TAG_RE = re.compile(r"\[Source\s+(\d+)\]")


@dataclass(frozen=True)
class SectionValidationResult:
    topic_name: str
    section_order: int
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class GuideValidationReport:
    is_valid: bool
    total_planned_topics: int
    total_sections: int
    missing_placeholders: int
    thin_sections: int
    visual_only_sections: int
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_valid": self.is_valid,
            "total_planned_topics": self.total_planned_topics,
            "total_sections": self.total_sections,
            "missing_placeholders": self.missing_placeholders,
            "thin_sections": self.thin_sections,
            "visual_only_sections": self.visual_only_sections,
            "errors": self.errors,
            "warnings": self.warnings,
        }


def validate_section_content(
    planned: PlannedSection,
    *,
    section_kind: str,
    content_markdown: str,
    visual_plan: Sequence[dict[str, Any]],
    grounding_mode: str = "strict",
) -> SectionValidationResult:
    errors: list[str] = []
    warnings: list[str] = []

    if not content_markdown or not content_markdown.strip():
        errors.append(f"Section '{planned.topic_name}' has empty content.")
        return SectionValidationResult(planned.topic_name, planned.section_order, errors, warnings)

    if planned.coverage_status == "MISSING" and grounding_mode == "strict":
        if section_kind != "missing_placeholder":
            errors.append(
                f"MISSING topic '{planned.topic_name}' must use an explicit missing_placeholder in strict mode."
            )
        return SectionValidationResult(planned.topic_name, planned.section_order, errors, warnings)

    # Block accidental internal storage path or developer jargon leaks in student prose
    if re.search(r"\bworkspaces/|R2\s+key|\bVISUAL_ONLY\b", content_markdown, re.IGNORECASE):
        errors.append(
            f"Section '{planned.topic_name}' contains internal storage path or system jargon."
        )

    # Verify every inline [Source N] points to an actual evidence source
    max_source_num = len(planned.evidence_sources)
    cited_nums = [int(m.group(1)) for m in _SOURCE_TAG_RE.finditer(content_markdown)]
    for num in cited_nums:
        if num < 1 or num > max_source_num:
            errors.append(
                f"Section '{planned.topic_name}' cites invalid [Source {num}] (valid range: 1..{max_source_num})."
            )
    if max_source_num > 0 and not cited_nums:
        warnings.append(f"Section '{planned.topic_name}' has no inline [Source N] citations.")

    # Verify every original_figure visual plan entry references a real topic asset key
    allowed_assets = set(planned.linked_asset_keys)
    for item in visual_plan:
        if item.get("visual_type") == "original_figure":
            akey = item.get("asset_key")
            if not akey or akey not in allowed_assets:
                errors.append(
                    f"Section '{planned.topic_name}' references unknown original_figure asset_key '{akey}'."
                )

    return SectionValidationResult(planned.topic_name, planned.section_order, errors, warnings)


def validate_guide(
    planned_sections: Sequence[PlannedSection],
    generated_rows: Sequence[dict[str, Any]],
    *,
    grounding_mode: str = "strict",
) -> GuideValidationReport:
    """Validate coverage, citations, visuals, and cross-section duplication across the whole guide."""
    errors: list[str] = []
    warnings: list[str] = []
    by_order = {int(r["section_order"]): r for r in generated_rows}

    missing_placeholders = 0
    thin_sections = 0
    visual_only_sections = 0
    seen_hashes: dict[str, str] = {}

    for planned in planned_sections:
        row = by_order.get(planned.section_order)
        if row is None:
            errors.append(f"Planned topic '{planned.topic_name}' is missing from generated guide.")
            continue

        skind = str(row.get("section_kind", ""))
        content = str(row.get("content_markdown", ""))
        vplan = list(row.get("visual_plan_json") or [])

        if skind == "missing_placeholder":
            missing_placeholders += 1
        if planned.coverage_status == "THIN":
            thin_sections += 1
        if planned.coverage_status == "VISUAL_ONLY":
            visual_only_sections += 1

        sec_res = validate_section_content(
            planned,
            section_kind=skind,
            content_markdown=content,
            visual_plan=vplan,
            grounding_mode=grounding_mode,
        )
        errors.extend(sec_res.errors)
        warnings.extend(sec_res.warnings)

        if skind != "missing_placeholder" and len(content.strip()) >= 120:
            chash = hashlib.sha256(content.strip().lower().encode("utf-8")).hexdigest()[:16]
            if chash in seen_hashes:
                warnings.append(
                    f"Duplicate content detected between '{seen_hashes[chash]}' and '{planned.topic_name}'."
                )
            else:
                seen_hashes[chash] = planned.topic_name

    return GuideValidationReport(
        is_valid=len(errors) == 0,
        total_planned_topics=len(planned_sections),
        total_sections=len(generated_rows),
        missing_placeholders=missing_placeholders,
        thin_sections=thin_sections,
        visual_only_sections=visual_only_sections,
        errors=errors,
        warnings=warnings,
    )
