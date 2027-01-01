"""Heuristic topic coverage analyzer excluding duplicates, headers/footers, and chunk overlap."""

from collections.abc import Sequence
from dataclasses import dataclass
import re

from backend.app.models.element import DocumentElement as ORMElement

DEFAULT_MIN_COVERED_WORDS = 60
_EXCLUDED_TYPES = frozenset({"header", "footer"})
_PROSE_TYPES = frozenset({"paragraph", "list_item", "caption", "equation", "code"})
_VISUAL_TYPES = frozenset({"image", "diagram"})
_WORD_RE = re.compile(r"[a-zA-Z0-9]{2,}")
_SENTENCE_SPLIT_RE = re.compile(r"(?:\n+|(?<=[.!?])\s+)")


@dataclass(frozen=True)
class CoverageEvaluation:
    status: str  # COVERED | THIN | VISUAL_ONLY | MISSING
    meaningful_word_count: int
    visual_count: int
    table_count: int
    reason: str


def _normalize_line(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def evaluate_topic_coverage(
    elements: Sequence[ORMElement],
    *,
    min_covered_words: int = DEFAULT_MIN_COVERED_WORDS,
) -> CoverageEvaluation:
    """Classify coverage using UNIQUE elements (never overlapping chunks)."""
    seen_element_ids: set[tuple[str, str]] = set()
    seen_lines: set[str] = set()
    seen_visual_hashes: set[str] = set()

    meaningful_words = 0
    visual_count = 0
    table_count = 0

    for el in elements:
        if el.element_type in _EXCLUDED_TYPES:
            continue
        el_key = (el.document_id, el.ir_element_id)
        if el_key in seen_element_ids:
            continue
        seen_element_ids.add(el_key)

        if el.element_type in _VISUAL_TYPES:
            vhash = el.asset_sha256 or el.asset_key or el.ir_element_id
            if vhash not in seen_visual_hashes:
                seen_visual_hashes.add(vhash)
                visual_count += 1
            # Count unique vision summary words if analyzed
            if el.vision_summary and el.vision_summary.strip():
                for line in _SENTENCE_SPLIT_RE.split(el.vision_summary):
                    norm = _normalize_line(line)
                    if norm and norm not in seen_lines:
                        seen_lines.add(norm)
                        meaningful_words += len(_WORD_RE.findall(norm))
            continue

        if el.element_type == "table":
            table_count += 1
            continue

        if el.element_type in _PROSE_TYPES:
            raw = (el.text or "").strip()
            if not raw:
                continue
            for line in _SENTENCE_SPLIT_RE.split(raw):
                norm = _normalize_line(line)
                if not norm or norm in seen_lines:
                    continue
                seen_lines.add(norm)
                meaningful_words += len(_WORD_RE.findall(norm))

    threshold = max(1, min_covered_words)

    if meaningful_words == 0 and visual_count == 0 and table_count == 0:
        return CoverageEvaluation(
            status="MISSING",
            meaningful_word_count=0,
            visual_count=0,
            table_count=0,
            reason=(
                "No relevant faculty text, diagrams, or tables were matched to this topic "
                "(initial heuristic)."
            ),
        )

    if meaningful_words < threshold and (visual_count > 0 or table_count > 0):
        return CoverageEvaluation(
            status="VISUAL_ONLY",
            meaningful_word_count=meaningful_words,
            visual_count=visual_count,
            table_count=table_count,
            reason=(
                f"Found {visual_count} diagram(s)/image(s) and {table_count} table(s), "
                f"but only {meaningful_words} meaningful word(s) (< {threshold} threshold; "
                "initial heuristic)."
            ),
        )

    if meaningful_words < threshold:
        return CoverageEvaluation(
            status="THIN",
            meaningful_word_count=meaningful_words,
            visual_count=visual_count,
            table_count=table_count,
            reason=(
                f"Only {meaningful_words} meaningful word(s) across deduplicated source "
                f"elements (< {threshold} threshold; initial heuristic)."
            ),
        )

    return CoverageEvaluation(
        status="COVERED",
        meaningful_word_count=meaningful_words,
        visual_count=visual_count,
        table_count=table_count,
        reason=(
            f"{meaningful_words} meaningful word(s) across deduplicated source elements "
            f"(>= {threshold} threshold; initial heuristic, not a guarantee of completeness)."
        ),
    )
