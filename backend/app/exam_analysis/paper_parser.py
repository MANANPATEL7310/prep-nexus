"""Group multi-photo past papers by paper_group_id, stitch pages in order, and split questions."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import re

from backend.app.models.document import Document
from backend.app.models.element import DocumentElement as ORMElement

_Q_HEADER_RE = re.compile(
    r"^\s*(?:Q(?:uestion)?\.?\s*(\d+)(?:\s*[\(\[]([a-z0-9]+)[\)\]])?|"
    r"(\d+)\s*[.)]\s+)"
    r"(.*)$",
    re.IGNORECASE,
)
_SUBPART_RE = re.compile(r"^\s*(?:[\(\[]([a-z]|[ivx]+)[\)\]]|([a-z])\))\s+(.+)$", re.IGNORECASE)
_MARKS_RE = re.compile(
    r"(?:\[(\d+(?:\.\d+)?)\s*(?:marks?|pts?|m)?\]|\((\d+(?:\.\d+)?)\s*(?:marks?|pts?|m)\)|(\d+(?:\.\d+)?)\s*marks?\b)",
    re.IGNORECASE,
)
_OR_LINE_RE = re.compile(r"^\s*OR\s*$", re.IGNORECASE)
_NOISE_LINE_RE = re.compile(
    r"^\s*(?:page\s+\d+\s*(?:of\s+\d+)?|total\s+marks|max\.?\s+marks|time\s*[:\-]|"
    r"instructions\s*[:\-]?|end\s+of\s+paper|roll\s+no)\b.*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ParsedPaperQuestion:
    paper_key: str
    paper_label: str
    exam_year: int | None
    exam_type: str | None
    question_number: str
    subpart: str | None
    question_text: str
    normalized_text: str
    marks: float | None
    page_start: int | None
    page_end: int | None
    source_document_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class LogicalPaperGroup:
    paper_key: str
    paper_label: str
    exam_year: int | None
    exam_type: str | None
    documents: list[Document]


def normalize_question_text(text: str) -> str:
    cleaned = _MARKS_RE.sub("", text.lower())
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _extract_marks(text: str) -> float | None:
    matches = list(_MARKS_RE.finditer(text))
    if not matches:
        return None
    m = matches[-1]
    raw = m.group(1) or m.group(2) or m.group(3)
    try:
        return float(raw) if raw is not None else None
    except ValueError:
        return None


def _build_paper_label(docs: Sequence[Document]) -> str:
    first = docs[0]
    parts: list[str] = []
    if first.exam_year:
        parts.append(str(first.exam_year))
    if first.exam_type:
        parts.append(first.exam_type)
    if not parts:
        parts.append(first.filename)
    return " ".join(parts)[:200]


def group_past_papers(documents: Sequence[Document]) -> list[LogicalPaperGroup]:
    """Group multi-photo uploads sharing paper_group_id and dedup identical single-file uploads."""
    past_docs = [d for d in documents if d.role == "past_paper" and d.status != "deleted"]
    buckets: dict[str, list[Document]] = {}
    for doc in past_docs:
        key = doc.paper_group_id or doc.id
        buckets.setdefault(key, []).append(doc)

    groups: list[LogicalPaperGroup] = []
    seen_paper_signatures: set[str] = set()

    for key, docs in sorted(buckets.items(), key=lambda kv: kv[0]):
        ordered = sorted(
            docs,
            key=lambda d: (
                d.page_order if d.page_order is not None else 9999,
                d.created_at,
                d.id,
            ),
        )
        # Dedup exact repeated upload sets (e.g. same PDF uploaded twice under different IDs)
        shas = [d.sha256 for d in ordered if d.sha256]
        if len(shas) == len(ordered) and shas:
            sig = "|".join(shas)
            if sig in seen_paper_signatures:
                continue
            seen_paper_signatures.add(sig)

        first = ordered[0]
        groups.append(
            LogicalPaperGroup(
                paper_key=key,
                paper_label=_build_paper_label(ordered),
                exam_year=next((d.exam_year for d in ordered if d.exam_year is not None), first.exam_year),
                exam_type=next((d.exam_type for d in ordered if d.exam_type), first.exam_type),
                documents=ordered,
            )
        )
    return groups


def parse_paper_group(
    group: LogicalPaperGroup,
    elements_by_doc: Mapping[str, Sequence[ORMElement]],
) -> list[ParsedPaperQuestion]:
    """Stitch ordered photo/PDF pages into one stream so cross-page questions stay whole."""
    lines: list[tuple[str, int, str]] = []  # (line_text, logical_page_number, doc_id)
    for idx, doc in enumerate(group.documents, start=1):
        els = sorted(
            elements_by_doc.get(doc.id, []),
            key=lambda e: (e.page_number or 0, e.reading_order),
        )
        for el in els:
            if el.element_type in ("header", "footer"):
                continue
            raw = (el.text or "").strip()
            if not raw:
                continue
            # For multi-photo papers, use page_order / position as logical page; for multi-page PDF, use PDF page
            logical_page = (
                (doc.page_order if doc.page_order is not None else idx)
                if len(group.documents) > 1
                else (el.page_number or 1)
            )
            for line in raw.splitlines():
                stripped = line.strip()
                if not stripped or _NOISE_LINE_RE.match(stripped) or _OR_LINE_RE.match(stripped):
                    continue
                lines.append((stripped, logical_page, doc.id))

    parsed: list[ParsedPaperQuestion] = []
    cur_qnum: str | None = None
    cur_sub: str | None = None
    cur_parts: list[str] = []
    cur_pages: list[int] = []
    cur_docs: list[str] = []

    def _flush() -> None:
        nonlocal cur_qnum, cur_sub, cur_parts, cur_pages, cur_docs
        if cur_qnum is None or not cur_parts:
            cur_parts = []
            cur_pages = []
            cur_docs = []
            return
        full_text = re.sub(r"\s+", " ", " ".join(cur_parts)).strip()
        if len(full_text) >= 8:
            parsed.append(
                ParsedPaperQuestion(
                    paper_key=group.paper_key,
                    paper_label=group.paper_label,
                    exam_year=group.exam_year,
                    exam_type=group.exam_type,
                    question_number=cur_qnum,
                    subpart=cur_sub,
                    question_text=full_text,
                    normalized_text=normalize_question_text(full_text),
                    marks=_extract_marks(full_text),
                    page_start=min(cur_pages) if cur_pages else None,
                    page_end=max(cur_pages) if cur_pages else None,
                    source_document_ids=list(dict.fromkeys(cur_docs)),
                )
            )
        cur_parts = []
        cur_pages = []
        cur_docs = []

    for line, page_no, doc_id in lines:
        mq = _Q_HEADER_RE.match(line)
        if mq:
            q_num = mq.group(1) or mq.group(3)
            q_sub = mq.group(2)
            body = (mq.group(4) or "").strip()
            _flush()
            cur_qnum = f"Q{q_num}"
            cur_sub = q_sub.lower() if q_sub else None
            if body:
                cur_parts.append(body)
                cur_pages.append(page_no)
                cur_docs.append(doc_id)
            continue

        ms = _SUBPART_RE.match(line)
        if ms and cur_qnum is not None:
            sub = (ms.group(1) or ms.group(2)).lower()
            body = ms.group(3).strip()
            _flush()
            cur_sub = sub
            cur_parts.append(body)
            cur_pages.append(page_no)
            cur_docs.append(doc_id)
            continue

        # Continuation line (including across Photo 1 -> Photo 2!)
        if cur_qnum is not None:
            cur_parts.append(line)
            cur_pages.append(page_no)
            cur_docs.append(doc_id)

    _flush()
    return parsed


def parse_all_past_papers(
    documents: Sequence[Document],
    elements_by_doc: Mapping[str, Sequence[ORMElement]],
) -> tuple[list[ParsedPaperQuestion], int]:
    """Return (all_parsed_questions, distinct_paper_count)."""
    groups = group_past_papers(documents)
    all_questions: list[ParsedPaperQuestion] = []
    for grp in groups:
        all_questions.extend(parse_paper_group(grp, elements_by_doc))
    return all_questions, len(groups)
