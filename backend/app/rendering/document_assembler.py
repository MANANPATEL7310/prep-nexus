"""Shared document assembler used identically by ReportLab PDF and python-docx renderers.

Supports:
- Concept-mode study guides
- Q&A-mode study guides
- Important questions exports (historical vs clearly labeled practice questions)

Completely independent of LLM execution and stateless for Modal CPU workers.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from io import BytesIO
import re
from typing import Any, Literal

from PIL import Image

from backend.app.models.generation import GuideSection, StudyGuide
from backend.app.models.question import ImportantQuestion
from backend.app.providers.storage.r2_client import ObjectStorageClient
from backend.app.rendering.diagrams.mermaid_renderer import DiagramRenderer

BlockKind = Literal["heading", "paragraph", "bullet", "callout", "code", "math", "table", "figure"]


@dataclass(frozen=True)
class ContentBlock:
    kind: BlockKind
    text: str = ""
    level: int = 3
    language: str = ""
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    figure_index: int = 0  # 1-based index into AssembledSection.figures


@dataclass(frozen=True)
class AssembledFigure:
    title: str
    caption: str
    png_bytes: bytes | None
    width_px: int | None
    height_px: int | None
    source_kind: str  # original_figure | mermaid_diagram | text_fallback
    fallback_text: str = ""


@dataclass(frozen=True)
class ReferenceEntry:
    ref_number: int
    citation_label: str
    filename: str
    page_number: int | None = None


@dataclass(frozen=True)
class AssembledSection:
    section_order: int
    unit_number: int | None
    unit_name: str
    topic_name: str
    coverage_status: str
    section_kind: str
    blocks: list[ContentBlock] = field(default_factory=list)
    figures: list[AssembledFigure] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AssembledDocument:
    title: str
    subtitle: str
    subject_name: str
    document_kind: str  # concept_guide | qa_guide | important_questions
    grounding_label: str
    version_label: str
    metadata_lines: list[str] = field(default_factory=list)
    toc_entries: list[tuple[str, str]] = field(default_factory=list)  # (unit_label, topic_title)
    sections: list[AssembledSection] = field(default_factory=list)
    references: list[ReferenceEntry] = field(default_factory=list)


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
_BULLET_RE = re.compile(r"^\s*[-*•]\s+(.+)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$")
_FIGURE_MARKER_RE = re.compile(r"\[\[FIGURE:(\d+)\]\]", re.IGNORECASE)


def _split_table_row(line: str) -> list[str]:
    inner = line.strip().strip("|")
    return [cell.strip() for cell in inner.split("|")]


def parse_markdown_blocks(markdown_text: str) -> list[ContentBlock]:
    """Parse structured Markdown (headings, bullets, callouts, tables, code, math, prose)."""
    lines = markdown_text.splitlines()
    blocks: list[ContentBlock] = []
    i = 0
    para_buf: list[str] = []

    def _flush_para() -> None:
        if para_buf:
            text = " ".join(part.strip() for part in para_buf if part.strip()).strip()
            if text:
                blocks.append(ContentBlock(kind="paragraph", text=text))
            para_buf.clear()

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()

        if not stripped:
            _flush_para()
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            _flush_para()
            lang = stripped[3:].strip()
            code_lines: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            blocks.append(ContentBlock(kind="code", text="\n".join(code_lines), language=lang))
            i += 1
            continue

        # Display math block $$...$$
        if stripped.startswith("$$"):
            _flush_para()
            if stripped.endswith("$$") and len(stripped) > 4:
                blocks.append(ContentBlock(kind="math", text=stripped[2:-2].strip()))
                i += 1
                continue
            math_lines = [stripped[2:].strip()]
            i += 1
            while i < len(lines):
                ln = lines[i].strip()
                if ln.endswith("$$"):
                    tail = ln[:-2].strip()
                    if tail:
                        math_lines.append(tail)
                    i += 1
                    break
                math_lines.append(ln)
                i += 1
            blocks.append(ContentBlock(kind="math", text="\n".join(math_lines).strip()))
            continue

        # Markdown table
        if stripped.startswith("|") and i + 1 < len(lines) and _TABLE_SEP_RE.match(lines[i + 1]):
            _flush_para()
            headers = _split_table_row(stripped)
            i += 2
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_split_table_row(lines[i]))
                i += 1
            blocks.append(ContentBlock(kind="table", headers=headers, rows=rows))
            continue

        # Heading
        mh = _HEADING_RE.match(stripped)
        if mh:
            _flush_para()
            blocks.append(ContentBlock(kind="heading", level=len(mh.group(1)), text=mh.group(2).strip()))
            i += 1
            continue

        # Callout blockquote
        if stripped.startswith(">"):
            _flush_para()
            quote_lines = [stripped[1:].strip()]
            i += 1
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote_lines.append(lines[i].strip()[1:].strip())
                i += 1
            blocks.append(ContentBlock(kind="callout", text=" ".join(quote_lines)))
            continue

        # Bullet item
        mb = _BULLET_RE.match(raw)
        if mb:
            _flush_para()
            blocks.append(ContentBlock(kind="bullet", text=mb.group(1).strip()))
            i += 1
            continue

        # Standalone inline figure marker [[FIGURE:N]]
        mf = _FIGURE_MARKER_RE.fullmatch(stripped)
        if mf:
            _flush_para()
            blocks.append(ContentBlock(kind="figure", figure_index=int(mf.group(1))))
            i += 1
            continue

        # Paragraph containing embedded [[FIGURE:N]] -> split so text and figure interleave!
        if _FIGURE_MARKER_RE.search(stripped):
            _flush_para()
            cursor = 0
            for match in _FIGURE_MARKER_RE.finditer(stripped):
                before = stripped[cursor : match.start()].strip()
                if before:
                    blocks.append(ContentBlock(kind="paragraph", text=before))
                blocks.append(ContentBlock(kind="figure", figure_index=int(match.group(1))))
                cursor = match.end()
            after = stripped[cursor:].strip()
            if after:
                blocks.append(ContentBlock(kind="paragraph", text=after))
            i += 1
            continue

        para_buf.append(stripped)
        i += 1

    _flush_para()
    return blocks


def _probe_image_size(png_bytes: bytes) -> tuple[int | None, int | None]:
    try:
        with Image.open(BytesIO(png_bytes)) as img:
            return img.size
    except Exception:
        return None, None


def _normalize_to_png(raw: bytes) -> bytes:
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return raw
    with Image.open(BytesIO(raw)) as img:
        buf = BytesIO()
        img.convert("RGB").save(buf, format="PNG")
        return buf.getvalue()


def assemble_study_guide(
    guide: StudyGuide,
    sections: Sequence[GuideSection],
    *,
    subject_name: str,
    storage: ObjectStorageClient | None = None,
    diagram_renderer: DiagramRenderer | None = None,
) -> AssembledDocument:
    """Assemble a saved StudyGuide into one unified structure for both PDF and DOCX."""
    renderer = diagram_renderer or DiagramRenderer()
    asset_cache: dict[str, bytes | None] = {}
    ref_map: dict[str, ReferenceEntry] = {}
    toc_entries: list[tuple[str, str]] = []
    assembled_sections: list[AssembledSection] = []

    ordered = sorted(sections, key=lambda s: s.section_order)
    for sec in ordered:
        unit_label = sec.unit_name or (f"Unit {sec.unit_number}" if sec.unit_number is not None else "General")
        toc_entries.append((unit_label, sec.topic_name))

        # Collect deduplicated global references
        for cit in (sec.citations_json or []):
            label = str(cit.get("citation_label") or cit.get("filename") or "").strip()
            if label and label not in ref_map:
                ref_map[label] = ReferenceEntry(
                    ref_number=len(ref_map) + 1,
                    citation_label=label,
                    filename=str(cit.get("filename") or label),
                    page_number=cit.get("page_number"),
                )

        blocks = parse_markdown_blocks(sec.content_markdown)
        figures: list[AssembledFigure] = []

        for vp in (sec.visual_plan_json or []):
            vtype = str(vp.get("visual_type") or "none")
            vtitle = str(vp.get("title") or sec.topic_name)

            if vtype == "original_figure":
                akey = str(vp.get("asset_key") or "")
                cit_label = str(vp.get("source_citation") or "")
                png_bytes: bytes | None = None
                if akey and storage is not None:
                    if akey not in asset_cache:
                        try:
                            raw = storage.get_object_bytes(akey)
                            asset_cache[akey] = _normalize_to_png(raw)
                        except Exception:
                            asset_cache[akey] = None
                    png_bytes = asset_cache[akey]
                if png_bytes is not None:
                    w, h = _probe_image_size(png_bytes)
                    figures.append(
                        AssembledFigure(
                            title=vtitle,
                            caption=f"Original figure — {cit_label}" if cit_label else vtitle,
                            png_bytes=png_bytes,
                            width_px=w,
                            height_px=h,
                            source_kind="original_figure",
                        )
                    )
                else:
                    figures.append(
                        AssembledFigure(
                            title=vtitle,
                            caption=vtitle,
                            png_bytes=None,
                            width_px=None,
                            height_px=None,
                            source_kind="text_fallback",
                            fallback_text=f"Original figure referenced ({cit_label or akey}).",
                        )
                    )
            elif vtype == "mermaid_diagram":
                spec = str(vp.get("mermaid_spec") or "")
                if spec:
                    rendered = renderer.render(spec, title=vtitle)
                    figures.append(
                        AssembledFigure(
                            title=vtitle,
                            caption=f"Diagram: {vtitle}",
                            png_bytes=rendered.png_bytes,
                            width_px=rendered.width_px,
                            height_px=rendered.height_px,
                            source_kind="mermaid_diagram" if rendered.png_bytes else "text_fallback",
                            fallback_text=rendered.fallback_text,
                        )
                    )

        # Interleave inline [[FIGURE:N]] markers cleanly; drop invalid markers and place any unplaced figure once
        valid_fig_count = len(figures)
        placed_indices: set[int] = set()
        interleaved_blocks: list[ContentBlock] = []
        for blk in blocks:
            if blk.kind == "figure":
                if 1 <= blk.figure_index <= valid_fig_count and blk.figure_index not in placed_indices:
                    placed_indices.add(blk.figure_index)
                    interleaved_blocks.append(blk)
                continue
            interleaved_blocks.append(blk)

        # Append any figure not explicitly placed inline (preserves backward compatibility)
        for fig_idx in range(1, valid_fig_count + 1):
            if fig_idx not in placed_indices:
                interleaved_blocks.append(ContentBlock(kind="figure", figure_index=fig_idx))

        assembled_sections.append(
            AssembledSection(
                section_order=sec.section_order,
                unit_number=sec.unit_number,
                unit_name=unit_label,
                topic_name=sec.topic_name,
                coverage_status=sec.coverage_status,
                section_kind=sec.section_kind,
                blocks=interleaved_blocks,
                figures=figures,
                warnings=list(sec.warnings_json or []),
            )
        )

    mode_label = "Q&A Revision Guide" if guide.mode == "qa" else "Concept Study Guide"
    grounding_label = (
        "STRICT (grounded exclusively in uploaded course material)"
        if guide.grounding_mode == "strict"
        else guide.grounding_mode.upper()
    )
    meta_lines = [
        f"Subject: {subject_name}",
        f"Format: {mode_label}",
        f"Grounding: {grounding_label}",
        f"Version: v{guide.version}",
        f"Topics / Sections: {len(assembled_sections)}",
    ]
    return AssembledDocument(
        title=guide.title,
        subtitle=mode_label,
        subject_name=subject_name,
        document_kind="qa_guide" if guide.mode == "qa" else "concept_guide",
        grounding_label=grounding_label,
        version_label=f"v{guide.version}",
        metadata_lines=meta_lines,
        toc_entries=toc_entries,
        sections=assembled_sections,
        references=list(ref_map.values()),
    )


def assemble_important_questions(
    questions: Sequence[ImportantQuestion],
    *,
    subject_name: str,
    distinct_paper_count: int = 0,
) -> AssembledDocument:
    """Assemble ranked historical and labeled practice questions for PDF/DOCX export."""
    historical = [q for q in questions if q.source_kind == "historical"]
    practice = [q for q in questions if q.source_kind == "practice_generated"]

    sections: list[AssembledSection] = []
    toc: list[tuple[str, str]] = []
    order = 0

    def _pack_group(group_title: str, items: Sequence[ImportantQuestion], unit_num: int) -> None:
        nonlocal order
        if not items:
            return
        order += 1
        blocks: list[ContentBlock] = []
        for q in items:
            label = "Past Paper" if q.source_kind == "historical" else "Practice Question"
            blocks.append(
                ContentBlock(
                    kind="heading",
                    level=3,
                    text=f"#{q.rank}. [{q.priority_tier.upper()} · {label}] {q.topic_name or 'General'}",
                )
            )
            blocks.append(ContentBlock(kind="paragraph", text=q.question_text))
            blocks.append(ContentBlock(kind="callout", text=f"Priority Score: {q.priority_score} — {q.reason}"))
        toc.append((f"Section {unit_num}", group_title))
        sections.append(
            AssembledSection(
                section_order=order,
                unit_number=unit_num,
                unit_name=f"Section {unit_num}",
                topic_name=group_title,
                coverage_status="COVERED",
                section_kind="qa",
                blocks=blocks,
            )
        )

    _pack_group("Historical Exam Questions (From Uploaded Past Papers)", historical, 1)
    _pack_group("Generated Practice Questions (Labeled — Not From Past Papers)", practice, 2)

    return AssembledDocument(
        title=f"{subject_name} — Important Questions",
        subtitle="Prioritized Exam Question Bank",
        subject_name=subject_name,
        document_kind="important_questions",
        grounding_label="Historical questions verified from uploaded papers; practice items explicitly labeled.",
        version_label="v1",
        metadata_lines=[
            f"Subject: {subject_name}",
            f"Distinct Past Papers Analyzed: {distinct_paper_count}",
            f"Historical Questions: {len(historical)}",
            f"Generated Practice Questions: {len(practice)}",
        ],
        toc_entries=toc,
        sections=sections,
        references=[],
    )
