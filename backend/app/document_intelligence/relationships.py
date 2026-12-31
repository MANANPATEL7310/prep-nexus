"""Rule-based element relationship detection for Document IR v1.0.

Detects five directed relationship types without AI calls:
- caption_of  : caption element -> nearest image/diagram/table on same page
- references  : text element citing 'Fig. X' / 'Table Y' -> matching target
- explains    : adjacent paragraph near an image/diagram/table
- continues   : paragraph starting next page after an unfinished paragraph
- illustrates : image/diagram -> nearest preceding heading on the same page
"""

import re

from backend.app.schemas.document_ir import (
    DocumentElement,
    DocumentIR,
    ElementRelationship,
)

_CAPTION_LABEL_RE = re.compile(
    r"^\s*(fig(?:ure)?|table|diagram|chart)\.?\s*(\d+(?:\.\d+)*)\b",
    re.IGNORECASE,
)
_REFERENCE_RE = re.compile(
    r"\b(fig(?:ure)?|table|diagram|chart)\.?\s*(\d+(?:\.\d+)*)\b",
    re.IGNORECASE,
)


def _canonical_label(kind: str, number: str) -> str:
    low = kind.lower()
    if low.startswith("fig"):
        prefix = "figure"
    elif low.startswith("tab"):
        prefix = "table"
    elif low.startswith("diag"):
        prefix = "diagram"
    else:
        prefix = "chart"
    return f"{prefix}:{number}"


def _vertical_distance(a: DocumentElement, b: DocumentElement) -> float:
    if a.bbox is not None and b.bbox is not None:
        ca = (a.bbox.y0 + a.bbox.y1) / 2.0
        cb = (b.bbox.y0 + b.bbox.y1) / 2.0
        return abs(ca - cb)
    # Fallback to normalized reading-order distance when bboxes are unavailable.
    return abs(a.order - b.order) * 0.25


def _add_unique(
    rels: list[ElementRelationship],
    seen: set[tuple[str, str, str]],
    source_id: str,
    target_id: str,
    rel_type: str,
    *,
    confidence: float,
    reason: str,
) -> None:
    if source_id == target_id:
        return
    key = (source_id, target_id, rel_type)
    if key in seen:
        return
    seen.add(key)
    rels.append(
        ElementRelationship(
            source_id=source_id,
            target_id=target_id,
            type=rel_type,  # type: ignore[arg-type]
            confidence=confidence,
            reason=reason,
        )
    )


def detect_relationships(doc: DocumentIR) -> list[ElementRelationship]:
    """Build deterministic directed relationships across a normalized DocumentIR."""
    rels: list[ElementRelationship] = []
    seen: set[tuple[str, str, str]] = {
        (r.source_id, r.target_id, r.type) for r in doc.relationships
    }
    labeled_targets: dict[str, str] = {}
    captioned_targets: set[str] = set()

    for page in doc.pages:
        elements = page.elements
        visuals_and_tables = [e for e in elements if e.type in ("image", "diagram", "table")]
        headings = [e for e in elements if e.type == "heading"]

        # 1. caption_of (caption -> nearest matching visual/table on the same page)
        for el in elements:
            if el.type != "caption" or not el.text:
                continue
            label_match = _CAPTION_LABEL_RE.match(el.text)
            is_table_caption = bool(
                label_match and label_match.group(1).lower().startswith("tab")
            )
            candidates = (
                [t for t in visuals_and_tables if t.type == "table"]
                if is_table_caption
                else [t for t in visuals_and_tables if t.type in ("image", "diagram")]
            ) or visuals_and_tables

            if not candidates:
                continue
            nearest = min(candidates, key=lambda t: _vertical_distance(el, t))
            _add_unique(
                rels,
                seen,
                el.id,
                nearest.id,
                "caption_of",
                confidence=0.90 if label_match else 0.75,
                reason="caption_proximity",
            )
            captioned_targets.add(nearest.id)
            if label_match:
                key = _canonical_label(label_match.group(1), label_match.group(2))
                labeled_targets.setdefault(key, nearest.id)

        # 2. illustrates (visual/diagram -> nearest preceding heading on the page)
        for vis in visuals_and_tables:
            if vis.type not in ("image", "diagram"):
                continue
            preceding = [h for h in headings if h.order < vis.order]
            if preceding:
                heading = preceding[-1]
                _add_unique(
                    rels,
                    seen,
                    vis.id,
                    heading.id,
                    "illustrates",
                    confidence=0.70,
                    reason="same_section_heading",
                )

        # 3. explains (adjacent paragraph right before/after an uncaptioned visual)
        for idx, el in enumerate(elements):
            if el.type not in ("image", "diagram"):
                continue
            if el.id in captioned_targets:
                continue
            if idx > 0 and elements[idx - 1].type == "paragraph":
                _add_unique(
                    rels,
                    seen,
                    elements[idx - 1].id,
                    el.id,
                    "explains",
                    confidence=0.60,
                    reason="preceding_paragraph",
                )
            elif idx + 1 < len(elements) and elements[idx + 1].type == "paragraph":
                _add_unique(
                    rels,
                    seen,
                    elements[idx + 1].id,
                    el.id,
                    "explains",
                    confidence=0.60,
                    reason="following_paragraph",
                )

    # 4. references (any paragraph/list item mentioning 'Fig. X' / 'Table Y')
    for page in doc.pages:
        for el in page.elements:
            if el.type not in ("paragraph", "list_item") or not el.text:
                continue
            for match in _REFERENCE_RE.finditer(el.text):
                key = _canonical_label(match.group(1), match.group(2))
                target_id = labeled_targets.get(key)
                if target_id:
                    _add_unique(
                        rels,
                        seen,
                        el.id,
                        target_id,
                        "references",
                        confidence=0.85,
                        reason=f"mentions_{key}",
                    )

    # 5. continues (next page opens with paragraph after unfinished previous paragraph)
    for idx in range(len(doc.pages) - 1):
        prev_page = doc.pages[idx]
        next_page = doc.pages[idx + 1]
        if not prev_page.elements or not next_page.elements:
            continue
        prev_last = next(
            (e for e in reversed(prev_page.elements) if e.type not in ("footer", "header")),
            None,
        )
        next_first = next(
            (e for e in next_page.elements if e.type not in ("header", "footer")),
            None,
        )
        if (
            prev_last is not None
            and next_first is not None
            and prev_last.type == "paragraph"
            and next_first.type == "paragraph"
            and prev_last.text
            and prev_last.text.rstrip()[-1:] not in (".", "!", "?", ":")
        ):
            _add_unique(
                rels,
                seen,
                next_first.id,
                prev_last.id,
                "continues",
                confidence=0.65,
                reason="unfinished_sentence_across_page",
            )

    return list(doc.relationships) + rels
