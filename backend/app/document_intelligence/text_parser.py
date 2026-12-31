"""Parser for plain TXT and Markdown (.md / .markdown) files."""

import re
from pathlib import Path

from markdown_it import MarkdownIt

from backend.app.document_intelligence.normalize import RawBlock, RawDocument, RawPage
from backend.app.schemas.document_ir import (
    DocumentRole,
    DocumentWarning,
    PageDimensions,
    TableData,
)

_UNIT_HEADING_RE = re.compile(r"^(?:unit|chapter|module|section)\s+\d+\b[:.\-\s]*.*$", re.IGNORECASE)
_BULLET_RE = re.compile(r"^\s*[-*•]\s+(.+)$")
_NUMBERED_ITEM_RE = re.compile(r"^\s*\d+[.)]\s+(.+)$")


def _read_text_with_warnings(path: Path) -> tuple[str, list[DocumentWarning]]:
    raw_bytes = path.read_bytes()
    warnings: list[DocumentWarning] = []
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        text = raw_bytes.decode("utf-8", errors="replace")
        warnings.append(
            DocumentWarning(
                code="decoding_warning",
                message=f"File '{path.name}' contained non-UTF-8 bytes ({exc.reason}); replaced invalid characters.",
                severity="warning",
                page_number=1,
            )
        )
    return text.replace("\r\n", "\n").replace("\r", "\n"), warnings


def _parse_plain_text(text: str) -> list[RawBlock]:
    blocks: list[RawBlock] = []
    for chunk in re.split(r"\n\s*\n", text.strip()):
        lines = [ln.rstrip() for ln in chunk.splitlines() if ln.strip()]
        if not lines:
            continue

        if len(lines) == 1 and _UNIT_HEADING_RE.match(lines[0].strip()):
            blocks.append(
                RawBlock(
                    type="heading",
                    text=lines[0].strip(),
                    heading_level=1,
                    extraction_method="native_text",
                )
            )
            continue

        # Split contiguous bullet/numbered items cleanly while keeping multi-line
        # prose paragraphs together.
        paragraph_buf: list[str] = []

        def flush_paragraph() -> None:
            if paragraph_buf:
                blocks.append(
                    RawBlock(
                        type="paragraph",
                        text=" ".join(paragraph_buf),
                        extraction_method="native_text",
                    )
                )
                paragraph_buf.clear()

        for line in lines:
            bullet_match = _BULLET_RE.match(line)
            num_match = _NUMBERED_ITEM_RE.match(line)
            if bullet_match:
                flush_paragraph()
                blocks.append(
                    RawBlock(
                        type="list_item",
                        text=bullet_match.group(1).strip(),
                        extraction_method="native_text",
                        metadata={"list_style": "bullet"},
                    )
                )
            elif num_match:
                flush_paragraph()
                blocks.append(
                    RawBlock(
                        type="list_item",
                        text=num_match.group(1).strip(),
                        extraction_method="native_text",
                        metadata={"list_style": "ordered"},
                    )
                )
            else:
                paragraph_buf.append(line.strip())

        flush_paragraph()

    return blocks


def _inline_text(token) -> str:
    """Extract clean readable text from a markdown-it inline token."""
    if not token.children:
        return token.content.strip()
    parts: list[str] = []
    for child in token.children:
        if child.type in ("text", "code_inline"):
            parts.append(child.content)
        elif child.type in ("softbreak", "hardbreak"):
            parts.append(" ")
        elif child.type == "image":
            alt = child.content.strip()
            src = child.attrGet("src") or ""
            parts.append(f"[Image: {alt}] ({src})" if src else f"[Image: {alt}]")
    return " ".join("".join(parts).split())


def _parse_markdown_table(tokens: list, start_idx: int) -> tuple[TableData, int]:
    """Parse a markdown-it table_open ... table_close slice into TableData."""
    headers: list[str] = []
    rows: list[list[str]] = []
    in_head = False
    current_row: list[str] = []
    idx = start_idx + 1

    while idx < len(tokens) and tokens[idx].type != "table_close":
        tok = tokens[idx]
        if tok.type == "thead_open":
            in_head = True
        elif tok.type == "thead_close":
            in_head = False
        elif tok.type == "tr_open":
            current_row = []
        elif tok.type == "tr_close":
            if in_head:
                headers = current_row
            else:
                rows.append(current_row)
        elif tok.type == "inline":
            current_row.append(_inline_text(tok))
        idx += 1

    return TableData(headers=headers, rows=rows), idx


def _parse_markdown(text: str) -> list[RawBlock]:
    md = MarkdownIt("commonmark").enable("table")
    tokens = md.parse(text)
    blocks: list[RawBlock] = []
    list_stack: list[str] = []
    i = 0

    while i < len(tokens):
        tok = tokens[i]

        if tok.type == "heading_open":
            level = int(tok.tag[1]) if tok.tag.startswith("h") else 1
            heading_text = ""
            if i + 1 < len(tokens) and tokens[i + 1].type == "inline":
                heading_text = _inline_text(tokens[i + 1])
                i += 2  # skip inline + heading_close
            if heading_text:
                blocks.append(
                    RawBlock(
                        type="heading",
                        text=heading_text,
                        heading_level=min(max(level, 1), 6),
                        extraction_method="native_text",
                    )
                )
        elif tok.type == "bullet_list_open":
            list_stack.append("bullet")
        elif tok.type == "ordered_list_open":
            list_stack.append("ordered")
        elif tok.type in ("bullet_list_close", "ordered_list_close"):
            if list_stack:
                list_stack.pop()
        elif tok.type in ("fence", "code_block"):
            lang = tok.info.strip().split()[0] if tok.type == "fence" and tok.info.strip() else None
            blocks.append(
                RawBlock(
                    type="code",
                    text=tok.content.rstrip("\n"),
                    language=lang,
                    extraction_method="native_text",
                )
            )
        elif tok.type == "table_open":
            table_data, end_idx = _parse_markdown_table(tokens, i)
            summary_lines = []
            if table_data.headers:
                summary_lines.append(" | ".join(table_data.headers))
            for r in table_data.rows:
                summary_lines.append(" | ".join(r))
            blocks.append(
                RawBlock(
                    type="table",
                    text="\n".join(summary_lines) or None,
                    table=table_data,
                    extraction_method="native_text",
                )
            )
            i = end_idx
        elif tok.type == "inline":
            content = _inline_text(tok)
            if content:
                if list_stack:
                    blocks.append(
                        RawBlock(
                            type="list_item",
                            text=content,
                            extraction_method="native_text",
                            metadata={
                                "list_style": list_stack[-1],
                                "list_depth": len(list_stack),
                            },
                        )
                    )
                else:
                    blocks.append(
                        RawBlock(
                            type="paragraph",
                            text=content,
                            extraction_method="native_text",
                        )
                    )
        i += 1

    return blocks


def parse_text_file(
    file_path: str | Path,
    *,
    document_id: str,
    file_type: str,
    role: DocumentRole = "faculty_material",
    sha256: str | None = None,
) -> RawDocument:
    """Parse a TXT or Markdown file into a RawDocument on a single logical page."""
    path = Path(file_path)
    text, warnings = _read_text_with_warnings(path)
    blocks = _parse_markdown(text) if file_type == "md" else _parse_plain_text(text)

    if not blocks:
        warnings.append(
            DocumentWarning(
                code="empty_text_file",
                message=f"File '{path.name}' contained no extractable text.",
                severity="warning",
                page_number=1,
            )
        )

    line_count = max(1, len(text.splitlines()))
    max_width = max((len(ln) for ln in text.splitlines()), default=1) or 1

    return RawDocument(
        document_id=document_id,
        filename=path.name,
        file_type=file_type,
        role=role,
        sha256=sha256,
        pages=[
            RawPage(
                page_number=1,
                page_label="Document",
                dimensions=PageDimensions(
                    width=float(max_width),
                    height=float(line_count),
                    unit="chars",
                ),
                blocks=blocks,
            )
        ],
        warnings=warnings,
        metadata={"line_count": line_count, "char_count": len(text)},
    )
