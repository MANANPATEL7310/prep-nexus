"""Plan one focused, cited section per selected topic without duplicating explanations across sections."""

from collections.abc import Sequence
from dataclasses import dataclass, field
import hashlib
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.document import Document
from backend.app.models.element import DocumentElement as ORMElement
from backend.app.models.question import PaperQuestion
from backend.app.models.topic import Topic, TopicSource

_TABLE_RE = re.compile(r"^\|.+\|\s*$", re.MULTILINE)
_CODE_RE = re.compile(r"```[\s\S]*?```")
_MATH_RE = re.compile(r"\$\$[\s\S]*?\$\$|\$[^$\n]+\$|\\[a-zA-Z]+")
_RAW_PATH_RE = re.compile(r"workspaces/[^\s`)\]]+|R2\s+key(?:\s+path)?\s*:?", re.IGNORECASE)


@dataclass(frozen=True)
class EvidenceSource:
    source_number: int
    document_id: str
    filename: str
    page_number: int | None
    ir_element_id: str | None
    chunk_id: str | None
    element_type: str
    asset_key: str | None
    text: str
    citation_label: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_number": self.source_number,
            "document_id": self.document_id,
            "filename": self.filename,
            "page_number": self.page_number,
            "ir_element_id": self.ir_element_id,
            "chunk_id": self.chunk_id,
            "element_type": self.element_type,
            "asset_key": self.asset_key,
            "citation_label": self.citation_label,
        }


@dataclass(frozen=True)
class PlannedSection:
    section_order: int
    topic_id: str
    topic_name: str
    unit_number: int | None
    unit_name: str | None
    coverage_status: str
    coverage_reason: str
    evidence_sources: list[EvidenceSource] = field(default_factory=list)
    linked_asset_keys: list[str] = field(default_factory=list)
    past_paper_questions: list[dict[str, Any]] = field(default_factory=list)
    has_tables: bool = False
    has_code: bool = False
    has_math: bool = False
    evidence_markdown: str = ""
    cache_key: str = ""
    warnings: list[str] = field(default_factory=list)


def _format_table(table_json: dict[str, Any] | None) -> str:
    if not table_json:
        return ""
    headers = [str(h).strip() for h in (table_json.get("headers") or [])]
    rows = [[str(c).strip() for c in row] for row in (table_json.get("rows") or [])]
    lines: list[str] = []
    if table_json.get("caption"):
        lines.append(f"Table: {table_json['caption']}")
    if headers:
        lines.append("| " + " | ".join(headers) + " |")
        lines.append("| " + " | ".join("---" for _ in headers) + " |")
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines).strip()


def _format_element_for_prompt(
    el: ORMElement,
    *,
    figure_number: int | None = None,
    page_prefix: str = "p.",
) -> str:
    if el.element_type == "table":
        return _format_table(el.table_json) or (el.text or "").strip()
    if el.element_type == "code":
        raw = (el.text or "").strip()
        if not raw:
            return ""
        lang = str((el.metadata_json or {}).get("language") or "").strip()
        return f"```{lang}\n{raw}\n```"
    if el.element_type in ("image", "diagram"):
        parts: list[str] = []
        fig_label = f"Figure {figure_number}" if figure_number is not None else "Figure"
        loc = f" ({page_prefix}{el.page_number})" if el.page_number is not None else ""
        if el.text and el.text.strip():
            parts.append(el.text.strip())
        if el.vision_summary and el.vision_summary.strip():
            cleaned_vis = _RAW_PATH_RE.sub("", el.vision_summary.strip()).strip()
            parts.append(f"[{fig_label}{loc} — Diagram Description]\n{cleaned_vis}")
        elif el.asset_key:
            # Never expose internal R2 paths or SHA-256 hashes to the LLM!
            parts.append(f"[{fig_label}{loc} — Visual diagram from lecture material]")
        return "\n".join(parts).strip()
    return (el.text or "").strip()


def _citation_label(filename: str, page_number: int | None, *, file_type: str = "") -> str:
    if page_number is None:
        return filename
    is_slides = file_type.lower() in ("pptx", "ppt") or filename.lower().endswith((".pptx", ".ppt"))
    prefix = "Slide " if is_slides else "p."
    return f"{filename} · {prefix}{page_number}"


def _compute_cache_key(
    *,
    mode: str,
    grounding_mode: str,
    topic: Topic,
    evidence_markdown: str,
    past_qs: Sequence[dict[str, Any]],
) -> str:
    q_sig = "|".join(str(q.get("question_text", "")) for q in past_qs)
    payload = f"{mode}\n{grounding_mode}\n{topic.name}\n{topic.coverage_status}\n{evidence_markdown}\n{q_sig}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def plan_guide_sections(
    db: Session,
    *,
    workspace_id: str,
    mode: str = "concept",
    grounding_mode: str = "strict",
    selected_topic_ids: Sequence[str] | None = None,
    max_sections: int = 60,
) -> list[PlannedSection]:
    """Build ordered, evidence-attached section blueprints strictly within one workspace."""
    stmt = (
        select(Topic)
        .where(Topic.workspace_id == workspace_id)
        .order_by(
            Topic.unit_number.is_(None),
            Topic.unit_number.asc(),
            Topic.display_order.asc(),
            Topic.name.asc(),
        )
    )
    if selected_topic_ids:
        stmt = stmt.where(Topic.id.in_(list(selected_topic_ids)))
    topics = list(db.execute(stmt).scalars().all())[:max_sections]
    if not topics:
        return []

    docs = {
        d.id: d
        for d in db.execute(select(Document).where(Document.workspace_id == workspace_id))
        .scalars()
        .all()
    }
    elements_by_doc_ir: dict[tuple[str, str], ORMElement] = {}
    for el in (
        db.execute(
            select(ORMElement)
            .where(ORMElement.workspace_id == workspace_id)
            .order_by(ORMElement.document_id.asc(), ORMElement.reading_order.asc())
        )
        .scalars()
        .all()
    ):
        elements_by_doc_ir[(el.document_id, el.ir_element_id)] = el

    sources_by_topic: dict[str, list[TopicSource]] = {}
    for src in (
        db.execute(select(TopicSource).where(TopicSource.workspace_id == workspace_id))
        .scalars()
        .all()
    ):
        sources_by_topic.setdefault(src.topic_id, []).append(src)

    paper_qs_by_topic: dict[str, list[PaperQuestion]] = {}
    for pq in (
        db.execute(
            select(PaperQuestion)
            .where(
                PaperQuestion.workspace_id == workspace_id,
                PaperQuestion.topic_id.is_not(None),
            )
            .order_by(PaperQuestion.exam_year.is_(None), PaperQuestion.exam_year.desc())
        )
        .scalars()
        .all()
    ):
        if pq.topic_id:
            paper_qs_by_topic.setdefault(pq.topic_id, []).append(pq)

    planned: list[PlannedSection] = []
    # Track already-claimed element bodies to prevent repeating identical explanations across sections
    claimed_body_hashes: set[str] = set()

    for order_idx, topic in enumerate(topics, start=1):
        t_sources = sources_by_topic.get(topic.id, [])
        evidence_sources: list[EvidenceSource] = []
        linked_assets: list[str] = []
        seen_assets: set[str] = set()
        seen_el_keys: set[tuple[str, str]] = set()
        warnings: list[str] = []
        has_tables = False
        has_code = False
        has_math = False

        # Collect unique faculty elements belonging to this topic
        topic_elements: list[ORMElement] = []
        for src in t_sources:
            if src.source_type == "syllabus":
                continue
            doc = docs.get(src.document_id)
            if doc is None or doc.role != "faculty_material":
                continue
            if src.ir_element_id:
                key = (src.document_id, src.ir_element_id)
                el = elements_by_doc_ir.get(key)
                if el is not None and key not in seen_el_keys:
                    seen_el_keys.add(key)
                    topic_elements.append(el)

        # Also pull elements referenced directly by matched chunks
        # (Already stored on TopicSource when Phase 8 mapped them; keep order stable)
        topic_elements.sort(key=lambda e: (e.document_id, e.page_number or 0, e.reading_order))

        md_blocks: list[str] = []
        figure_num_by_asset: dict[str, int] = {}
        for el in topic_elements:
            if el.element_type in ("header", "footer"):
                continue
            doc = docs.get(el.document_id)
            fname = doc.filename if doc is not None else el.document_id
            ftype = doc.file_type if doc is not None else ""
            is_slides = ftype.lower() in ("pptx", "ppt") or fname.lower().endswith((".pptx", ".ppt"))
            fig_num: int | None = None
            if el.asset_key:
                if el.asset_key not in figure_num_by_asset:
                    figure_num_by_asset[el.asset_key] = len(figure_num_by_asset) + 1
                fig_num = figure_num_by_asset[el.asset_key]

            text = _format_element_for_prompt(
                el,
                figure_number=fig_num,
                page_prefix="Slide " if is_slides else "p.",
            )
            if not text and not el.asset_key:
                continue

            # Soft dedup across sections: skip identical long prose blocks already assigned earlier
            if el.element_type == "paragraph" and len(text) >= 80:
                bhash = hashlib.sha256(text.lower().strip().encode("utf-8")).hexdigest()[:16]
                if bhash in claimed_body_hashes:
                    warnings.append(f"Skipped duplicate excerpt already covered earlier ({el.ir_element_id}).")
                    continue
                claimed_body_hashes.add(bhash)

            src_num = len(evidence_sources) + 1
            label = _citation_label(fname, el.page_number, file_type=ftype)

            if el.asset_key and el.asset_key not in seen_assets:
                seen_assets.add(el.asset_key)
                linked_assets.append(el.asset_key)

            if el.element_type == "table" or _TABLE_RE.search(text):
                has_tables = True
            if el.element_type == "code" or _CODE_RE.search(text):
                has_code = True
            if el.element_type == "equation" or _MATH_RE.search(text):
                has_math = True

            evidence_sources.append(
                EvidenceSource(
                    source_number=src_num,
                    document_id=el.document_id,
                    filename=fname,
                    page_number=el.page_number,
                    ir_element_id=el.ir_element_id,
                    chunk_id=None,
                    element_type=el.element_type,
                    asset_key=el.asset_key,
                    text=text,
                    citation_label=label,
                )
            )
            md_blocks.append(f"[Source {src_num}: {label}]\n{text}")

        evidence_md = "\n\n".join(md_blocks).strip()
        past_qs = [
            {
                "paper_label": pq.paper_label,
                "exam_year": pq.exam_year,
                "question_number": pq.question_number,
                "marks": pq.marks,
                "question_text": pq.question_text,
            }
            for pq in paper_qs_by_topic.get(topic.id, [])
        ]

        planned.append(
            PlannedSection(
                section_order=order_idx,
                topic_id=topic.id,
                topic_name=topic.name,
                unit_number=topic.unit_number,
                unit_name=topic.unit_name,
                coverage_status=topic.coverage_status,
                coverage_reason=topic.coverage_reason,
                evidence_sources=evidence_sources,
                linked_asset_keys=linked_assets,
                past_paper_questions=past_qs,
                has_tables=has_tables,
                has_code=has_code,
                has_math=has_math,
                evidence_markdown=evidence_md,
                cache_key=_compute_cache_key(
                    mode=mode,
                    grounding_mode=grounding_mode,
                    topic=topic,
                    evidence_markdown=evidence_md,
                    past_qs=past_qs,
                ),
                warnings=warnings,
            )
        )
    return planned
