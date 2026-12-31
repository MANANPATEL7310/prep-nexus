"""PowerPoint (.pptx) slide parser preserving slide numbers, visuals, tables, and notes."""

import re
from pathlib import Path

from backend.app.document_intelligence.normalize import RawBlock, RawDocument, RawPage
from backend.app.document_intelligence.office_converter import (
    LibreOfficeError,
    find_libreoffice,
    render_presentation_slides,
)
from backend.app.document_intelligence.visuals import AssetStore, normalize_bbox
from backend.app.schemas.document_ir import (
    DocumentRole,
    DocumentWarning,
    PageDimensions,
    TableData,
)

_CAPTION_RE = re.compile(
    r"^\s*(?:fig(?:ure)?|table|diagram|chart)\.?\s*\d+(?:\.\d+)*\b",
    re.IGNORECASE,
)


def _shape_bbox(shape, slide_width: float, slide_height: float):
    left = getattr(shape, "left", None)
    top = getattr(shape, "top", None)
    width = getattr(shape, "width", None)
    height = getattr(shape, "height", None)
    if left is None or top is None or width is None or height is None:
        return None
    return normalize_bbox(
        float(left),
        float(top),
        float(left) + float(width),
        float(top) + float(height),
        slide_width,
        slide_height,
    )


def _extract_table(shape, slide_width: float, slide_height: float) -> RawBlock | None:
    tbl = shape.table
    cleaned_rows: list[list[str]] = [
        [cell.text.replace("\n", " ").strip() for cell in row.cells]
        for row in tbl.rows
    ]
    cleaned_rows = [r for r in cleaned_rows if any(c for c in r)]
    if not cleaned_rows:
        return None

    headers = cleaned_rows[0] if len(cleaned_rows) >= 2 else []
    rows = cleaned_rows[1:] if len(cleaned_rows) >= 2 else cleaned_rows
    summary = []
    if headers:
        summary.append(" | ".join(headers))
    summary.extend(" | ".join(r) for r in rows)

    return RawBlock(
        type="table",
        text="\n".join(summary) or None,
        table=TableData(headers=headers, rows=rows),
        bbox=_shape_bbox(shape, slide_width, slide_height),
        extraction_method="pptx_python_pptx",
    )


def _extract_text_blocks(
    shape,
    slide_width: float,
    slide_height: float,
    title_shape_id: int | None,
) -> list[RawBlock]:
    bbox = _shape_bbox(shape, slide_width, slide_height)
    is_title = title_shape_id is not None and shape.shape_id == title_shape_id
    blocks: list[RawBlock] = []

    if is_title:
        title_text = " ".join(
            p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip()
        ).strip()
        if title_text:
            blocks.append(
                RawBlock(
                    type="heading",
                    text=title_text,
                    heading_level=1,
                    bbox=bbox,
                    extraction_method="pptx_python_pptx",
                )
            )
        return blocks

    for para in shape.text_frame.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        if _CAPTION_RE.match(text):
            blocks.append(
                RawBlock(
                    type="caption",
                    text=text,
                    bbox=bbox,
                    extraction_method="pptx_python_pptx",
                )
            )
        elif para.level > 0 or len(shape.text_frame.paragraphs) > 1:
            blocks.append(
                RawBlock(
                    type="list_item",
                    text=text,
                    bbox=bbox,
                    extraction_method="pptx_python_pptx",
                    metadata={"list_depth": int(para.level) + 1},
                )
            )
        else:
            blocks.append(
                RawBlock(
                    type="paragraph",
                    text=text,
                    bbox=bbox,
                    extraction_method="pptx_python_pptx",
                )
            )

    return blocks


def _iter_shapes_recursive(shapes, warnings: list[DocumentWarning], slide_number: int):
    """Yield leaf shapes, recursing into groups and warning about compound diagrams."""
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            warnings.append(
                DocumentWarning(
                    code="grouped_shape_detected",
                    message=(
                        f"Slide {slide_number} contains grouped shapes; "
                        "slide rendering via LibreOffice runs in Step 2.6."
                    ),
                    severity="warning",
                    page_number=slide_number,
                )
            )
            yield from _iter_shapes_recursive(shape.shapes, warnings, slide_number)
        else:
            yield shape


def parse_pptx_file(
    file_path: str | Path,
    *,
    document_id: str,
    role: DocumentRole = "faculty_material",
    sha256: str | None = None,
    output_dir: Path | None = None,
    save_assets: bool = False,
    original_filename: str | None = None,
    file_type: str = "pptx",
    render_diagrams: bool = True,
) -> RawDocument:
    """Extract PPTX slides (headings, text, tables, filtered images, speaker notes)."""
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    path = Path(file_path)
    prs = Presentation(str(path))
    slide_width = float(prs.slide_width or 1)
    slide_height = float(prs.slide_height or 1)

    asset_store = AssetStore(
        document_id=document_id,
        output_dir=output_dir,
        save_files=save_assets,
    )
    pages: list[RawPage] = []
    diagram_slides: set[int] = set()

    for idx, slide in enumerate(prs.slides):
        slide_number = idx + 1
        page_warnings: list[DocumentWarning] = []
        blocks: list[RawBlock] = []

        title_shape = slide.shapes.title
        title_shape_id = title_shape.shape_id if title_shape is not None else None
        connector_count = 0

        for shape in _iter_shapes_recursive(slide.shapes, page_warnings, slide_number):
            if shape.shape_type == MSO_SHAPE_TYPE.LINE:
                connector_count += 1
                continue

            if getattr(shape, "has_table", False):
                table_block = _extract_table(shape, slide_width, slide_height)
                if table_block is not None:
                    blocks.append(table_block)
                continue

            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                image = shape.image
                width_px, height_px = image.size
                asset = asset_store.register_image(
                    image.blob,
                    ext=image.ext or "png",
                    width_px=width_px,
                    height_px=height_px,
                    page_number=slide_number,
                    bbox=_shape_bbox(shape, slide_width, slide_height),
                    source="embedded",
                )
                if asset is not None:
                    blocks.append(
                        RawBlock(
                            type="image",
                            bbox=asset.bbox,
                            asset_id=asset.asset_id,
                            extraction_method="pptx_python_pptx",
                            metadata={
                                "width_px": asset.width_px,
                                "height_px": asset.height_px,
                            },
                        )
                    )
                continue

            if getattr(shape, "has_text_frame", False):
                blocks.extend(
                    _extract_text_blocks(shape, slide_width, slide_height, title_shape_id)
                )

        if connector_count >= 2:
            page_warnings.append(
                DocumentWarning(
                    code="native_shape_diagram_detected",
                    message=(
                        f"Slide {slide_number} contains {connector_count} connector lines; "
                        "render slide via LibreOffice in Step 2.6 to preserve vector diagram."
                    ),
                    severity="warning",
                    page_number=slide_number,
                )
            )

        # Sort slide shapes top-to-bottom, left-to-right.
        blocks.sort(
            key=lambda blk: (
                blk.bbox.y0 if blk.bbox is not None else 0.0,
                blk.bbox.x0 if blk.bbox is not None else 0.0,
            )
        )

        # Extract speaker notes after visible slide content.
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes_text = slide.notes_slide.notes_text_frame.text.strip()
            if notes_text:
                blocks.append(
                    RawBlock(
                        type="paragraph",
                        text=notes_text,
                        extraction_method="pptx_python_pptx",
                        metadata={"source": "speaker_notes"},
                    )
                )

        # Deduplicate repeated grouped_shape warnings on the same slide.
        unique_warnings: list[DocumentWarning] = []
        seen_codes: set[str] = set()
        for w in page_warnings:
            if w.code not in seen_codes:
                seen_codes.add(w.code)
                unique_warnings.append(w)
            if w.code in ("grouped_shape_detected", "native_shape_diagram_detected"):
                diagram_slides.add(slide_number)

        pages.append(
            RawPage(
                page_number=slide_number,
                page_label=f"Slide {slide_number}",
                dimensions=PageDimensions(width=slide_width, height=slide_height, unit="emu"),
                blocks=blocks,
                warnings=unique_warnings,
            )
        )

    # Render slides containing grouped shapes or multi-connector native diagrams
    # via LibreOffice so vector diagrams are preserved as visual assets.
    rendered_count = 0
    if render_diagrams and diagram_slides and find_libreoffice():
        try:
            rendered_map = render_presentation_slides(path, slide_numbers=diagram_slides)
            for rpage in pages:
                if rpage.page_number not in rendered_map:
                    continue
                png_bytes, w_px, h_px = rendered_map[rpage.page_number]
                asset = asset_store.register_image(
                    png_bytes,
                    ext="png",
                    width_px=w_px,
                    height_px=h_px,
                    page_number=rpage.page_number,
                    bbox=normalize_bbox(0, 0, 1, 1, 1.0, 1.0),
                    source="rendered_slide",
                )
                if asset is not None:
                    rendered_count += 1
                    rpage.blocks.append(
                        RawBlock(
                            type="diagram",
                            bbox=asset.bbox,
                            asset_id=asset.asset_id,
                            extraction_method="rendered_slide",
                            metadata={"width_px": w_px, "height_px": h_px},
                        )
                    )
        except LibreOfficeError as exc:
            for rpage in pages:
                if rpage.page_number in diagram_slides:
                    rpage.warnings.append(
                        DocumentWarning(
                            code="slide_render_failed",
                            message=str(exc),
                            severity="warning",
                            page_number=rpage.page_number,
                        )
                    )

    return RawDocument(
        document_id=document_id,
        filename=original_filename or path.name,
        file_type=file_type,
        role=role,
        sha256=sha256,
        pages=pages,
        assets=asset_store.assets,
        metadata={
            "slide_count": len(pages),
            "skipped_small_images": asset_store.skipped_small,
            "deduplicated_images": asset_store.deduplicated,
            "rendered_diagram_slides": rendered_count,
        },
    )
