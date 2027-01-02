"""Extract candidate units and topics from syllabus and faculty-material elements."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import re

from backend.app.models.document import Document
from backend.app.models.element import DocumentElement as ORMElement

_UNIT_HEADER_RE = re.compile(
    r"^\s*(?:unit|module|chapter|section)\s*[-:#]?\s*(\d+|[ivx]+)\s*[:.\-–—]?\s*(.*)$",
    re.IGNORECASE,
)
_NOISE_HEADING_RE = re.compile(
    r"^(?:thank\s*you|thanks|questions\??|q\s*&\s*a|references|bibliography|"
    r"table\s+of\s+contents|contents|agenda|outline|summary|conclusion|"
    r"introduction|intro|overview|recap|review|fact\s*check|goals|"
    r"the\s+good\s+and\s+the\s+bad|chronology|learning\s+objectives|"
    r"objectives|welcome|next\s+steps|homework|assignment|"
    r"index|appendix|slide\s*\d+|page\s*\d+|\d+)$",
    re.IGNORECASE,
)
_LEADING_NUM_RE = re.compile(r"^\s*(?:\d+(?:\.\d+)*[).:\-–—]?\s*|[•*\-–—]\s*)")

_ROMAN_MAP = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}


@dataclass(frozen=True)
class CandidateTopic:
    name: str
    document_id: str
    ir_element_id: str | None
    page_number: int | None
    unit_number: int | None = None
    unit_name: str | None = None
    from_syllabus: bool = False
    order_hint: int = 0


def _parse_unit_number(token: str) -> int | None:
    low = token.strip().lower()
    if low.isdigit():
        return int(low)
    return _ROMAN_MAP.get(low)


def _clean_topic_name(raw: str) -> str:
    cleaned = _LEADING_NUM_RE.sub("", raw.strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" :;,.-–—")
    return cleaned


def _is_meaningful_topic_name(name: str) -> bool:
    if len(name) < 3 or len(name) > 160:
        return False
    if _NOISE_HEADING_RE.match(name.strip()):
        return False
    alpha_chars = sum(1 for ch in name if ch.isalpha())
    return alpha_chars >= 3


def _split_syllabus_items(text: str) -> list[str]:
    """Split comma/semicolon/newline-separated syllabus lists without breaking parentheticals."""
    items: list[str] = []
    for line in re.split(r"[\n;]+", text):
        parts: list[str] = []
        depth = 0
        start = 0
        for idx, ch in enumerate(line):
            if ch == "(":
                depth += 1
            elif ch == ")" and depth > 0:
                depth -= 1
            elif ch == "," and depth == 0:
                parts.append(line[start:idx])
                start = idx + 1
        parts.append(line[start:])
        for part in parts:
            cleaned = _clean_topic_name(part)
            if _is_meaningful_topic_name(cleaned):
                items.append(cleaned)
    return items


def extract_candidate_topics(
    documents: Sequence[Document],
    elements_by_doc: Mapping[str, Sequence[ORMElement]],
) -> tuple[list[CandidateTopic], bool]:
    """Return (candidate_topics, has_syllabus) preserving provenance and unit structure."""
    syllabus_docs = [d for d in documents if d.role == "syllabus" and d.status != "deleted"]
    material_docs = [d for d in documents if d.role == "faculty_material" and d.status != "deleted"]

    candidates: list[CandidateTopic] = []
    order = 0

    for doc in syllabus_docs:
        elements = sorted(
            elements_by_doc.get(doc.id, []),
            key=lambda e: (e.reading_order, e.page_number or 0),
        )
        current_unit_num: int | None = None
        current_unit_name: str | None = None

        for el in elements:
            if el.element_type in ("header", "footer"):
                continue
            raw = (el.text or "").strip()
            if not raw:
                continue

            m = _UNIT_HEADER_RE.match(raw)
            if m:
                current_unit_num = _parse_unit_number(m.group(1))
                title = _clean_topic_name(m.group(2))
                current_unit_name = (
                    f"Unit {current_unit_num}: {title}"
                    if (current_unit_num is not None and title)
                    else (f"Unit {current_unit_num}" if current_unit_num is not None else raw)
                )
                if title and _is_meaningful_topic_name(title):
                    order += 1
                    candidates.append(
                        CandidateTopic(
                            name=title,
                            document_id=doc.id,
                            ir_element_id=el.ir_element_id,
                            page_number=el.page_number,
                            unit_number=current_unit_num,
                            unit_name=current_unit_name,
                            from_syllabus=True,
                            order_hint=order,
                        )
                    )
                continue

            if el.element_type in ("heading", "paragraph", "list_item"):
                for item in _split_syllabus_items(raw):
                    order += 1
                    candidates.append(
                        CandidateTopic(
                            name=item,
                            document_id=doc.id,
                            ir_element_id=el.ir_element_id,
                            page_number=el.page_number,
                            unit_number=current_unit_num,
                            unit_name=current_unit_name,
                            from_syllabus=True,
                            order_hint=order,
                        )
                    )

    for doc in material_docs:
        elements = sorted(
            elements_by_doc.get(doc.id, []),
            key=lambda e: (e.reading_order, e.page_number or 0),
        )
        # Fallback group label uses the clean lecture filename (avoids 34x 'General' in TOC)
        stem = re.sub(r"\.[^.]+$", "", doc.filename).replace("_", " ").strip()
        default_unit_name = stem[:80] if stem else None
        current_unit_num = None
        current_unit_name = default_unit_name

        for el in elements:
            if el.element_type != "heading":
                continue
            raw = (el.text or "").strip()
            if not raw:
                continue
            m = _UNIT_HEADER_RE.match(raw)
            if m:
                current_unit_num = _parse_unit_number(m.group(1))
                title = _clean_topic_name(m.group(2))
                current_unit_name = (
                    f"Unit {current_unit_num}: {title}"
                    if (current_unit_num is not None and title)
                    else (f"Unit {current_unit_num}" if current_unit_num is not None else raw)
                )
                name = title if title else raw
            else:
                name = _clean_topic_name(raw)

            if not _is_meaningful_topic_name(name):
                continue
            order += 1
            candidates.append(
                CandidateTopic(
                    name=name,
                    document_id=doc.id,
                    ir_element_id=el.ir_element_id,
                    page_number=el.page_number,
                    unit_number=current_unit_num,
                    unit_name=current_unit_name,
                    from_syllabus=False,
                    order_hint=order,
                )
            )

    return candidates, bool(syllabus_docs)
