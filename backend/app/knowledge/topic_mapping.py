"""Map canonical topics to unique source elements and chunks (strictly faculty material)."""

from collections.abc import Sequence
from dataclasses import dataclass, field
import re

from backend.app.knowledge.topic_normalization import NormalizedTopicGroup, normalize_tokens
from backend.app.models.chunk import DocumentChunk
from backend.app.models.element import DocumentElement as ORMElement

_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+")


@dataclass
class MappedSourceRef:
    document_id: str
    chunk_id: str | None
    ir_element_id: str | None
    page_number: int | None
    source_type: str  # element | visual | table | chunk | syllabus
    asset_key: str | None = None
    relevance_score: float = 1.0
    match_reason: str = "exact_match"


@dataclass
class TopicMappingResult:
    group: NormalizedTopicGroup
    matched_elements: list[ORMElement] = field(default_factory=list)
    matched_chunks: list[DocumentChunk] = field(default_factory=list)
    sources: list[MappedSourceRef] = field(default_factory=list)


def _norm_phrase(text: str) -> str:
    return " ".join(tok.lower() for tok in _TOKEN_RE.findall(text))


def _section_elements_by_heading(
    elements: Sequence[ORMElement],
) -> dict[tuple[str, str], list[ORMElement]]:
    """Group each document's elements under their owning heading ir_element_id."""
    by_doc: dict[str, list[ORMElement]] = {}
    for el in elements:
        by_doc.setdefault(el.document_id, []).append(el)

    sections: dict[tuple[str, str], list[ORMElement]] = {}
    for doc_id, doc_els in by_doc.items():
        ordered = sorted(doc_els, key=lambda e: (e.reading_order, e.page_number or 0))
        stack: list[tuple[int, str]] = []
        for el in ordered:
            if el.element_type in ("header", "footer"):
                continue
            if el.element_type == "heading":
                raw_lvl = (el.metadata_json or {}).get("heading_level")
                lvl = int(raw_lvl) if isinstance(raw_lvl, int) and 1 <= raw_lvl <= 6 else 1
                while stack and stack[-1][0] >= lvl:
                    stack.pop()
                stack.append((lvl, el.ir_element_id))
                sections.setdefault((doc_id, el.ir_element_id), []).append(el)
                continue
            # Attribute body element to every active ancestor heading (tightest section first)
            for _lvl, hid in stack:
                sections.setdefault((doc_id, hid), []).append(el)
    return sections


def _matches_name_or_alias(
    text: str,
    phrases: list[str],
    token_sets: list[set[str]],
) -> tuple[bool, float, str]:
    low = _norm_phrase(text)
    if not low:
        return False, 0.0, ""
    for phrase in phrases:
        if len(phrase) >= 4 and phrase in low:
            return True, 1.0, "phrase_match"
    text_tokens = set(normalize_tokens(text))
    best = 0.0
    for tset in token_sets:
        if not tset:
            continue
        overlap = len(tset & text_tokens) / len(tset)
        if len(tset) >= 2 and overlap >= 0.8:
            best = max(best, overlap)
    if best > 0.0:
        return True, round(best, 3), "token_match"
    return False, 0.0, ""


def map_topics_to_sources(
    groups: Sequence[NormalizedTopicGroup],
    *,
    faculty_elements: Sequence[ORMElement],
    faculty_chunks: Sequence[DocumentChunk],
) -> list[TopicMappingResult]:
    """Attach unique faculty elements (for coverage) and chunks (for citations) to each topic."""
    section_map = _section_elements_by_heading(faculty_elements)
    elements_by_doc_ir: dict[tuple[str, str], ORMElement] = {
        (el.document_id, el.ir_element_id): el for el in faculty_elements
    }

    results: list[TopicMappingResult] = []
    for group in groups:
        all_names = [group.canonical_name, *group.aliases]
        phrases = list(dict.fromkeys(_norm_phrase(n) for n in all_names if _norm_phrase(n)))
        token_sets = [set(normalize_tokens(n)) for n in all_names if normalize_tokens(n)]

        matched_el_map: dict[str, ORMElement] = {}
        matched_chunk_map: dict[str, DocumentChunk] = {}
        sources: list[MappedSourceRef] = []
        seen_source_keys: set[tuple[str, str | None, str | None]] = set()

        def _add_source(ref: MappedSourceRef) -> None:
            skey = (ref.document_id, ref.ir_element_id, ref.chunk_id)
            if skey not in seen_source_keys:
                seen_source_keys.add(skey)
                sources.append(ref)

        # 1. Exact candidate provenance (heading section elements from faculty docs)
        for cand in group.candidates:
            if cand.from_syllabus:
                _add_source(
                    MappedSourceRef(
                        document_id=cand.document_id,
                        chunk_id=None,
                        ir_element_id=cand.ir_element_id,
                        page_number=cand.page_number,
                        source_type="syllabus",
                        relevance_score=1.0,
                        match_reason="syllabus_entry",
                    )
                )
                continue
            if cand.ir_element_id:
                sec_els = section_map.get((cand.document_id, cand.ir_element_id), [])
                for el in sec_els:
                    matched_el_map[el.id] = el

        # 2. Match faculty chunks via heading_path or content phrase/token match
        for chunk in faculty_chunks:
            hit, score, reason = _matches_name_or_alias(
                chunk.heading_path or "",
                phrases,
                token_sets,
            )
            if not hit:
                hit, score, reason = _matches_name_or_alias(
                    chunk.search_text,
                    phrases,
                    token_sets,
                )
            if hit:
                matched_chunk_map[chunk.id] = chunk
                _add_source(
                    MappedSourceRef(
                        document_id=chunk.document_id,
                        chunk_id=chunk.id,
                        ir_element_id=(chunk.element_ids_json[0] if chunk.element_ids_json else None),
                        page_number=chunk.page_start,
                        source_type="chunk",
                        asset_key=(chunk.asset_keys_json[0] if chunk.asset_keys_json else None),
                        relevance_score=score,
                        match_reason=reason,
                    )
                )
                # Pull referenced unique elements so coverage word count stays overlap-free
                for ir_id in (chunk.element_ids_json or []):
                    el = elements_by_doc_ir.get((chunk.document_id, ir_id))
                    if el is not None:
                        matched_el_map[el.id] = el

        # 3. Record figure & table source refs explicitly from unique elements
        for el in matched_el_map.values():
            if el.element_type in ("image", "diagram") and el.asset_key:
                _add_source(
                    MappedSourceRef(
                        document_id=el.document_id,
                        chunk_id=None,
                        ir_element_id=el.ir_element_id,
                        page_number=el.page_number,
                        source_type="visual",
                        asset_key=el.asset_key,
                        relevance_score=1.0,
                        match_reason="linked_visual",
                    )
                )
            elif el.element_type == "table":
                _add_source(
                    MappedSourceRef(
                        document_id=el.document_id,
                        chunk_id=None,
                        ir_element_id=el.ir_element_id,
                        page_number=el.page_number,
                        source_type="table",
                        relevance_score=1.0,
                        match_reason="linked_table",
                    )
                )
            elif el.element_type == "heading":
                _add_source(
                    MappedSourceRef(
                        document_id=el.document_id,
                        chunk_id=None,
                        ir_element_id=el.ir_element_id,
                        page_number=el.page_number,
                        source_type="element",
                        relevance_score=1.0,
                        match_reason="heading_match",
                    )
                )

        results.append(
            TopicMappingResult(
                group=group,
                matched_elements=list(matched_el_map.values()),
                matched_chunks=list(matched_chunk_map.values()),
                sources=sources,
            )
        )
    return results
