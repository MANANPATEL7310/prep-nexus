"""Digital PDF parser using PyMuPDF (primary) and pdfplumber (tables)."""

import re
import statistics
from pathlib import Path

from backend.app.document_intelligence.normalize import RawBlock, RawDocument, RawPage
from backend.app.document_intelligence.ocr import extract_ocr_blocks
from backend.app.document_intelligence.visuals import (
    AssetStore,
    bbox_overlap_ratio,
    normalize_bbox,
)
from backend.app.schemas.document_ir import (
    BoundingBox,
    DocumentRole,
    DocumentWarning,
    PageDimensions,
    TableData,
)

_CAPTION_RE = re.compile(
    r"^\s*(?:fig(?:ure)?|table|diagram|chart)\.?\s*\d+(?:\.\d+)*\b",
    re.IGNORECASE,
)
_BULLET_RE = re.compile(r"^\s*(?:[-*•▪◦‣])\s+(.+)$")
_NUMBERED_LIST_RE = re.compile(r"^\s*\d+[.)]\s+(.+)$")
_MONO_FONTS = ("courier", "mono", "consolas", "menlo", "fira", "sourcecode", "inconsolata")

SCANNED_TEXT_CHAR_THRESHOLD = 30
SCANNED_IMAGE_AREA_THRESHOLD = 0.30
TABLE_OVERLAP_THRESHOLD = 0.50


def _estimate_median_font_size(pdf_doc) -> float:
    sizes: list[float] = []
    for page in pdf_doc:
        page_dict = page.get_text("dict")
        if not isinstance(page_dict, dict):
            continue
        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    txt = span.get("text", "").strip()
                    sz = span.get("size", 0.0)
                    if txt and sz > 0:
                        sizes.extend([float(sz)] * min(len(txt), 50))
    return float(statistics.median(sizes)) if sizes else 11.0


def _extract_tables_with_pdfplumber(
    plumber_page,
    page_width: float,
    page_height: float,
) -> tuple[list[RawBlock], list[BoundingBox]]:
    blocks: list[RawBlock] = []
    table_bboxes: list[BoundingBox] = []

    for tbl in plumber_page.find_tables():
        raw_rows = tbl.extract() or []
        cleaned_rows: list[list[str]] = [
            [(cell or "").replace("\n", " ").strip() for cell in row]
            for row in raw_rows
            if row and any((c or "").strip() for c in row)
        ]
        if not cleaned_rows:
            continue

        bbox = normalize_bbox(
            tbl.bbox[0], tbl.bbox[1], tbl.bbox[2], tbl.bbox[3], page_width, page_height
        )
        if bbox is not None:
            table_bboxes.append(bbox)

        headers = cleaned_rows[0] if len(cleaned_rows) >= 2 else []
        rows = cleaned_rows[1:] if len(cleaned_rows) >= 2 else cleaned_rows
        table_data = TableData(headers=headers, rows=rows)
        summary_lines = []
        if headers:
            summary_lines.append(" | ".join(headers))
        summary_lines.extend(" | ".join(r) for r in rows)

        blocks.append(
            RawBlock(
                type="table",
                text="\n".join(summary_lines) or None,
                table=table_data,
                bbox=bbox,
                extraction_method="pdf_pdfplumber",
            )
        )

    return blocks, table_bboxes


def _classify_text_block(
    text: str,
    max_font: float,
    avg_font: float,
    is_bold: bool,
    is_mono: bool,
    median_font: float,
) -> tuple[str, int | None]:
    stripped = text.strip()
    if _CAPTION_RE.match(stripped):
        return "caption", None
    if is_mono and ("\n" in stripped or len(stripped) > 15):
        return "code", None
    if len(stripped) <= 140 and "\n" not in stripped:
        if max_font >= median_font * 1.35:
            return "heading", 1
        if max_font >= median_font * 1.15:
            return "heading", 2
        if is_bold and avg_font >= median_font * 1.02 and not stripped.endswith("."):
            return "heading", 3
    if _BULLET_RE.match(stripped) or _NUMBERED_LIST_RE.match(stripped):
        return "list_item", None
    return "paragraph", None


def parse_pdf_file(
    file_path: str | Path,
    *,
    document_id: str,
    role: DocumentRole = "faculty_material",
    sha256: str | None = None,
    output_dir: Path | None = None,
    save_assets: bool = False,
    enable_ocr: bool = True,
) -> RawDocument:
    """Extract text blocks, bounding boxes, tables, and filtered images from a PDF."""
    import pdfplumber
    import pymupdf

    path = Path(file_path)
    warnings: list[DocumentWarning] = []
    pages: list[RawPage] = []
    asset_store = AssetStore(
        document_id=document_id,
        output_dir=output_dir,
        save_files=save_assets,
    )

    with pymupdf.open(str(path)) as pdf_doc, pdfplumber.open(str(path)) as plumber_doc:
        median_font = _estimate_median_font_size(pdf_doc)
        pdf_meta = {
            k: v
            for k, v in (pdf_doc.metadata or {}).items()
            if isinstance(v, str) and v.strip()
        }

        for idx, page in enumerate(pdf_doc):
            page_number = idx + 1
            page_width = float(page.rect.width)
            page_height = float(page.rect.height)
            page_warnings: list[DocumentWarning] = []
            blocks: list[RawBlock] = []

            # 1. Tables via pdfplumber (with bounding boxes to avoid duplicate text).
            plumber_page = plumber_doc.pages[idx]
            table_blocks, table_bboxes = _extract_tables_with_pdfplumber(
                plumber_page, page_width, page_height
            )
            blocks.extend(table_blocks)

            # 2. Text blocks via PyMuPDF.
            page_dict = page.get_text("dict")
            total_text_chars = 0
            raw_blocks = page_dict.get("blocks", []) if isinstance(page_dict, dict) else []

            for b in raw_blocks:
                if b.get("type") != 0:
                    continue
                bbox = normalize_bbox(
                    b["bbox"][0], b["bbox"][1], b["bbox"][2], b["bbox"][3], page_width, page_height
                )
                if bbox is not None and any(
                    bbox_overlap_ratio(bbox, tb) >= TABLE_OVERLAP_THRESHOLD
                    for tb in table_bboxes
                ):
                    continue

                lines_text: list[str] = []
                font_sizes: list[float] = []
                bold_chars = 0
                mono_chars = 0
                block_chars = 0

                for line in b.get("lines", []):
                    spans = line.get("spans", [])
                    line_str = "".join(s.get("text", "") for s in spans).strip()
                    if line_str:
                        lines_text.append(line_str)
                    for span in spans:
                        stext = span.get("text", "").strip()
                        if not stext:
                            continue
                        n = len(stext)
                        block_chars += n
                        sz = float(span.get("size", median_font))
                        font_sizes.extend([sz] * n)
                        flags = int(span.get("flags", 0))
                        font_name = str(span.get("font", "")).lower()
                        if (flags & 16) or "bold" in font_name:
                            bold_chars += n
                        if any(m in font_name for m in _MONO_FONTS):
                            mono_chars += n

                full_text = "\n".join(lines_text).strip()
                if not full_text:
                    continue

                total_text_chars += len(full_text)
                max_font = max(font_sizes) if font_sizes else median_font
                avg_font = sum(font_sizes) / len(font_sizes) if font_sizes else median_font
                is_bold = block_chars > 0 and (bold_chars / block_chars) >= 0.7
                is_mono = block_chars > 0 and (mono_chars / block_chars) >= 0.7

                el_type, heading_level = _classify_text_block(
                    full_text, max_font, avg_font, is_bold, is_mono, median_font
                )
                if el_type == "list_item":
                    cleaned = _BULLET_RE.sub(r"\1", full_text)
                    cleaned = _NUMBERED_LIST_RE.sub(r"\1", cleaned).strip()
                    full_text = cleaned or full_text

                blocks.append(
                    RawBlock(
                        type=el_type,  # type: ignore[arg-type]
                        text=full_text,
                        heading_level=heading_level,
                        bbox=bbox,
                        extraction_method="pdf_pymupdf",
                        metadata={"max_font_size": round(max_font, 1)},
                    )
                )

            # 3. Embedded images via PyMuPDF (filtered & SHA-256 deduplicated).
            max_image_area_ratio = 0.0
            for img_info in page.get_image_info(xrefs=True):
                xref = img_info.get("xref")
                raw_bbox = img_info.get("bbox")
                bbox = (
                    normalize_bbox(
                        raw_bbox[0], raw_bbox[1], raw_bbox[2], raw_bbox[3], page_width, page_height
                    )
                    if raw_bbox
                    else None
                )
                if bbox is not None:
                    area = (bbox.x1 - bbox.x0) * (bbox.y1 - bbox.y0)
                    max_image_area_ratio = max(max_image_area_ratio, area)

                if not xref:
                    continue
                extracted = pdf_doc.extract_image(xref)
                if not extracted or not extracted.get("image"):
                    continue

                asset = asset_store.register_image(
                    extracted["image"],
                    ext=extracted.get("ext", "png"),
                    width_px=extracted.get("width"),
                    height_px=extracted.get("height"),
                    page_number=page_number,
                    bbox=bbox,
                    source="embedded",
                )
                if asset is None:
                    continue

                blocks.append(
                    RawBlock(
                        type="image",
                        bbox=bbox,
                        asset_id=asset.asset_id,
                        extraction_method="pdf_pymupdf",
                        metadata={
                            "width_px": asset.width_px,
                            "height_px": asset.height_px,
                        },
                    )
                )

            # 4. Sort in natural top-to-bottom, left-to-right reading order.
            blocks.sort(
                key=lambda blk: (
                    blk.bbox.y0 if blk.bbox is not None else 0.0,
                    blk.bbox.x0 if blk.bbox is not None else 0.0,
                )
            )

            is_scanned = (
                total_text_chars < SCANNED_TEXT_CHAR_THRESHOLD
                and max_image_area_ratio >= SCANNED_IMAGE_AREA_THRESHOLD
            )
            if is_scanned:
                page_warnings.append(
                    DocumentWarning(
                        code="scanned_page_detected",
                        message=(
                            f"Page {page_number} appears scanned "
                            f"(text_chars={total_text_chars}, image_area={max_image_area_ratio:.2f})."
                        ),
                        severity="warning",
                        page_number=page_number,
                    )
                )
                if enable_ocr:
                    pix = page.get_pixmap(dpi=200, alpha=False)
                    ocr_blocks, ocr_warnings = extract_ocr_blocks(
                        pix.tobytes("png"),
                        page_number=page_number,
                        preprocess=True,
                    )
                    blocks.extend(ocr_blocks)
                    page_warnings.extend(ocr_warnings)

            pages.append(
                RawPage(
                    page_number=page_number,
                    page_label=f"Page {page_number}",
                    dimensions=PageDimensions(width=page_width, height=page_height, unit="pt"),
                    is_scanned=is_scanned,
                    blocks=blocks,
                    warnings=page_warnings,
                )
            )

    return RawDocument(
        document_id=document_id,
        filename=path.name,
        file_type="pdf",
        role=role,
        sha256=sha256,
        pages=pages,
        assets=asset_store.assets,
        warnings=warnings,
        metadata={
            "pdf_metadata": pdf_meta,
            "skipped_small_images": asset_store.skipped_small,
            "deduplicated_images": asset_store.deduplicated,
        },
    )
