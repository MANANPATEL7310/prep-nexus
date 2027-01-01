"""Section-aware document chunker keeping tables, code blocks, captions, and figure links intact."""

from dataclasses import dataclass, field
import hashlib
from typing import Any, Sequence

from backend.app.models.element import DocumentElement as ORMElement

DEFAULT_MAX_WORDS = 500
DEFAULT_OVERLAP_ELEMENTS = 1
_SKIP_TYPES = frozenset({"header", "footer"})


@dataclass(frozen=True)
class ChunkDraft:
    chunk_index: int
    heading_path: str | None
    page_start: int | None
    page_end: int | None
    content: str
    search_text: str
    word_count: int
    content_sha256: str
    element_ids: list[str] = field(default_factory=list)
    asset_keys: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Piece:
    ir_element_id: str
    element_type: str
    page_number: int | None
    text: str
    word_count: int
    asset_key: str | None = None
    is_atomic_block: bool = False  # tables/code kept whole


def _count_words(text: str) -> int:
    return len(text.split())


def _format_table_markdown(table_json: dict[str, Any] | None) -> str:
    if not table_json:
        return ""
    headers = [str(h).strip() for h in (table_json.get("headers") or [])]
    rows = [[str(c).strip() for c in row] for row in (table_json.get("rows") or [])]
    caption = (table_json.get("caption") or "").strip()
    lines: list[str] = []
    if caption:
        lines.append(f"Table: {caption}")
    if headers:
        lines.append("| " + " | ".join(headers) + " |")
        lines.append("| " + " | ".join("---" for _ in headers) + " |")
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines).strip()


def _format_element_text(el: ORMElement) -> tuple[str, bool]:
    """Return (formatted_text, is_atomic_block)."""
    etype = el.element_type
    if etype == "table":
        md = _format_table_markdown(el.table_json)
        return (md or (el.text or "").strip()), True
    if etype == "code":
        raw = (el.text or "").strip()
        if not raw:
            return "", True
        lang = str((el.metadata_json or {}).get("language") or "").strip()
        return f"```{lang}\n{raw}\n```", True
    if etype in ("image", "diagram"):
        parts: list[str] = []
        if el.text and el.text.strip():
            parts.append(el.text.strip())
        if el.vision_summary and el.vision_summary.strip():
            parts.append(f"[Figure Analysis]\n{el.vision_summary.strip()}")
        return "\n".join(parts).strip(), False
    if etype == "list_item":
        raw = (el.text or "").strip()
        return (f"- {raw}" if raw and not raw.startswith(("-", "*", "•")) else raw), False
    return (el.text or "").strip(), False


def _compute_chunk_sha256(heading_path: str | None, content: str) -> str:
    payload = f"{heading_path or ''}\n---\n{content}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _split_oversized_text(text: str, max_words: int) -> list[str]:
    words = text.split()
    if len(words) <= max_words:
        return [text]
    chunks: list[str] = []
    start = 0
    step = max(50, max_words - 40)
    while start < len(words):
        end = min(len(words), start + max_words)
        chunks.append(" ".join(words[start:end]))
        if end >= len(words):
            break
        start += step
    return chunks


def _finalize_chunk(
    chunk_index: int,
    heading_path: str | None,
    pieces: list[_Piece],
) -> ChunkDraft:
    body_parts = [p.text for p in pieces if p.text]
    body = "\n\n".join(body_parts).strip()
    pages = [p.page_number for p in pieces if p.page_number is not None]
    page_start = min(pages) if pages else None
    page_end = max(pages) if pages else None

    element_ids = list(dict.fromkeys(p.ir_element_id for p in pieces))
    asset_keys = list(dict.fromkeys(p.asset_key for p in pieces if p.asset_key))

    if heading_path and (not body_parts or not body.startswith(heading_path.split(" > ")[-1])):
        content = f"[{heading_path}]\n{body}" if body else f"[{heading_path}]"
    else:
        content = body

    # Visual-only chunk without caption/vision text still needs non-empty text for embeddings
    if not content.strip():
        page_label = f"page {page_start}" if page_start is not None else "document"
        content = f"[Visual figure on {page_label}: {len(asset_keys)} extracted image(s)]"

    search_text = " ".join(part for part in [heading_path or "", body] if part).strip() or content
    word_count = _count_words(content)

    return ChunkDraft(
        chunk_index=chunk_index,
        heading_path=heading_path,
        page_start=page_start,
        page_end=page_end,
        content=content,
        search_text=search_text,
        word_count=word_count,
        content_sha256=_compute_chunk_sha256(heading_path, content),
        element_ids=element_ids,
        asset_keys=asset_keys,
        metadata={
            "element_types": sorted({p.element_type for p in pieces}),
            "has_visuals": bool(asset_keys),
        },
    )


def build_chunks_from_elements(
    elements: Sequence[ORMElement],
    *,
    max_words: int = DEFAULT_MAX_WORDS,
    overlap_elements: int = DEFAULT_OVERLAP_ELEMENTS,
) -> list[ChunkDraft]:
    """Group ordered DocumentElement rows into section-aware chunks with citation metadata."""
    ordered = sorted(elements, key=lambda e: (e.reading_order, e.page_number or 0, e.ir_element_id))
    heading_stack: list[tuple[int, str]] = []
    chunks: list[ChunkDraft] = []
    current_pieces: list[_Piece] = []
    current_words = 0

    def _current_heading_path() -> str | None:
        if not heading_stack:
            return None
        return " > ".join(text for _lvl, text in heading_stack)[:500]

    def _flush(keep_overlap: bool = False) -> None:
        nonlocal current_pieces, current_words
        if not any(p.text or p.asset_key for p in current_pieces):
            current_pieces = []
            current_words = 0
            return
        chunks.append(_finalize_chunk(len(chunks), _current_heading_path(), current_pieces))
        if keep_overlap and overlap_elements > 0:
            carry = [
                p
                for p in current_pieces[-overlap_elements:]
                if p.element_type != "heading" and not p.is_atomic_block and p.word_count <= max_words // 2
            ]
            current_pieces = list(carry)
            current_words = sum(p.word_count for p in current_pieces)
        else:
            current_pieces = []
            current_words = 0

    for el in ordered:
        if el.element_type in _SKIP_TYPES:
            continue

        if el.element_type == "heading":
            title = (el.text or "").strip()
            if not title:
                continue
            # Only flush previous section if it already has non-heading body content.
            # Consecutive headings (e.g. H1 -> H2) combine into a single heading_path!
            has_body = any(p.element_type != "heading" for p in current_pieces)
            if current_pieces and has_body:
                _flush(keep_overlap=False)
            elif current_pieces:
                current_pieces = []
                current_words = 0
            raw_level = (el.metadata_json or {}).get("heading_level")
            level = int(raw_level) if isinstance(raw_level, int) and 1 <= raw_level <= 6 else 1
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            current_pieces.append(
                _Piece(
                    ir_element_id=el.ir_element_id,
                    element_type="heading",
                    page_number=el.page_number,
                    text=title,
                    word_count=_count_words(title),
                )
            )
            current_words += _count_words(title)
            continue

        text, is_atomic = _format_element_text(el)
        if not text and not el.asset_key:
            continue

        wc = _count_words(text)
        # Split oversized non-atomic prose so chunks stay under max_words
        if not is_atomic and wc > max_words:
            if current_pieces:
                _flush(keep_overlap=False)
            for segment in _split_oversized_text(text, max_words):
                seg_wc = _count_words(segment)
                chunks.append(
                    _finalize_chunk(
                        len(chunks),
                        _current_heading_path(),
                        [
                            _Piece(
                                ir_element_id=el.ir_element_id,
                                element_type=el.element_type,
                                page_number=el.page_number,
                                text=segment,
                                word_count=seg_wc,
                                asset_key=el.asset_key,
                            )
                        ],
                    )
                )
            continue

        # Flush before exceeding max_words (atomic tables/code start their own chunk cleanly)
        if current_pieces and (current_words + wc > max_words) and any(p.element_type != "heading" for p in current_pieces):
            _flush(keep_overlap=not is_atomic)

        current_pieces.append(
            _Piece(
                ir_element_id=el.ir_element_id,
                element_type=el.element_type,
                page_number=el.page_number,
                text=text,
                word_count=wc,
                asset_key=el.asset_key,
                is_atomic_block=is_atomic,
            )
        )
        current_words += wc

    if current_pieces:
        _flush(keep_overlap=False)

    return chunks
