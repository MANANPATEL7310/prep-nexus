"""Microsoft Word (.docx) parser preserving reading order, tables, and embedded images."""

import re
from io import BytesIO
from pathlib import Path

from backend.app.document_intelligence.normalize import RawBlock, RawDocument, RawPage
from backend.app.document_intelligence.visuals import AssetStore
from backend.app.schemas.document_ir import DocumentRole, TableData

_CAPTION_RE = re.compile(
    r"^\s*(?:fig(?:ure)?|table|diagram|chart)\.?\s*\d+(?:\.\d+)*\b",
    re.IGNORECASE,
)
_HEADING_STYLE_RE = re.compile(r"^heading\s*(\d+)$", re.IGNORECASE)

_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _iter_body_items(doc):
    """Yield Paragraph and Table objects in exact document body order."""
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            yield Paragraph(child, doc)
        elif isinstance(child, CT_Tbl):
            yield Table(child, doc)


def _extract_paragraph_images(para, asset_store: AssetStore) -> list[RawBlock]:
    from PIL import Image

    blocks: list[RawBlock] = []
    for blip in para._p.findall(f".//{{{_A_NS}}}blip"):
        r_id = blip.get(f"{{{_R_NS}}}embed")
        if not r_id:
            continue
        part = para.part.related_parts.get(r_id)
        if part is None or not getattr(part, "blob", None):
            continue
        blob: bytes = part.blob
        content_type = str(getattr(part, "content_type", "image/png")).lower()
        ext = content_type.split("/")[-1].replace("jpeg", "jpg")
        try:
            with Image.open(BytesIO(blob)) as im:
                width_px, height_px = im.size
        except Exception:
            width_px, height_px = None, None

        asset = asset_store.register_image(
            blob,
            ext=ext,
            width_px=width_px,
            height_px=height_px,
            page_number=1,
            bbox=None,
            source="embedded",
        )
        if asset is not None:
            blocks.append(
                RawBlock(
                    type="image",
                    asset_id=asset.asset_id,
                    extraction_method="docx_python_docx",
                    metadata={
                        "width_px": asset.width_px,
                        "height_px": asset.height_px,
                    },
                )
            )
    return blocks


def _classify_paragraph(para, text: str) -> tuple[str, int | None]:
    style_name = (para.style.name if para.style is not None else "") or ""
    low_style = style_name.strip().lower()

    if low_style == "title":
        return "heading", 1
    if low_style == "subtitle":
        return "heading", 2
    heading_match = _HEADING_STYLE_RE.match(low_style)
    if heading_match:
        level = int(heading_match.group(1))
        return "heading", min(max(level, 1), 6)

    if "caption" in low_style or _CAPTION_RE.match(text):
        return "caption", None

    is_list = "list" in low_style or para._p.find(f".//{{{_W_NS}}}numPr") is not None
    if is_list:
        return "list_item", None

    return "paragraph", None


def parse_docx_file(
    file_path: str | Path,
    *,
    document_id: str,
    role: DocumentRole = "faculty_material",
    sha256: str | None = None,
    output_dir: Path | None = None,
    save_assets: bool = False,
) -> RawDocument:
    """Extract headings, paragraphs, lists, captions, tables, and images from DOCX."""
    from docx import Document
    from docx.table import Table

    path = Path(file_path)
    doc = Document(str(path))
    asset_store = AssetStore(
        document_id=document_id,
        output_dir=output_dir,
        save_files=save_assets,
    )
    blocks: list[RawBlock] = []

    for item in _iter_body_items(doc):
        if isinstance(item, Table):
            cleaned_rows: list[list[str]] = [
                [cell.text.replace("\n", " ").strip() for cell in row.cells]
                for row in item.rows
            ]
            cleaned_rows = [r for r in cleaned_rows if any(c for c in r)]
            if not cleaned_rows:
                continue
            headers = cleaned_rows[0] if len(cleaned_rows) >= 2 else []
            rows = cleaned_rows[1:] if len(cleaned_rows) >= 2 else cleaned_rows
            summary = []
            if headers:
                summary.append(" | ".join(headers))
            summary.extend(" | ".join(r) for r in rows)
            blocks.append(
                RawBlock(
                    type="table",
                    text="\n".join(summary) or None,
                    table=TableData(headers=headers, rows=rows),
                    extraction_method="docx_python_docx",
                )
            )
            continue

        # Paragraph: preserve inline images and text in reading order.
        text = item.text.strip()
        if text:
            el_type, heading_level = _classify_paragraph(item, text)
            blocks.append(
                RawBlock(
                    type=el_type,  # type: ignore[arg-type]
                    text=text,
                    heading_level=heading_level,
                    extraction_method="docx_python_docx",
                )
            )
        blocks.extend(_extract_paragraph_images(item, asset_store))

    return RawDocument(
        document_id=document_id,
        filename=path.name,
        file_type="docx",
        role=role,
        sha256=sha256,
        pages=[
            RawPage(
                page_number=1,
                page_label="Document",
                blocks=blocks,
            )
        ],
        assets=asset_store.assets,
        metadata={
            "skipped_small_images": asset_store.skipped_small,
            "deduplicated_images": asset_store.deduplicated,
        },
    )
