"""Tesseract OCR extraction returning normalized blocks and confidence warnings."""

import shutil
from collections import defaultdict
from io import BytesIO
from pathlib import Path

from backend.app.document_intelligence.image_preprocessor import preprocess_image_bytes
from backend.app.document_intelligence.normalize import RawBlock, RawDocument, RawPage
from backend.app.document_intelligence.validation import LOW_OCR_CONFIDENCE_THRESHOLD
from backend.app.document_intelligence.visuals import AssetStore, normalize_bbox
from backend.app.schemas.document_ir import (
    DocumentRole,
    DocumentWarning,
    PageDimensions,
)


def is_tesseract_available() -> bool:
    """Return True if the system `tesseract` executable is available on PATH."""
    return shutil.which("tesseract") is not None


def extract_ocr_blocks(
    image_bytes: bytes,
    *,
    page_number: int = 1,
    lang: str = "eng",
    preprocess: bool = True,
) -> tuple[list[RawBlock], list[DocumentWarning]]:
    """Run Tesseract OCR on image bytes and group words into positioned paragraphs."""
    warnings: list[DocumentWarning] = []
    if not is_tesseract_available():
        warnings.append(
            DocumentWarning(
                code="tesseract_unavailable",
                message=(
                    f"Page {page_number}: 'tesseract' binary not found on PATH; "
                    "skipping OCR."
                ),
                severity="warning",
                page_number=page_number,
            )
        )
        return [], warnings

    import pytesseract
    from PIL import Image
    from pytesseract import Output

    if preprocess:
        prep = preprocess_image_bytes(image_bytes)
        ocr_bytes = prep.image_bytes
        img_w, img_h = prep.width_px, prep.height_px
        prep_meta = prep.metadata
    else:
        ocr_bytes = image_bytes
        with Image.open(BytesIO(ocr_bytes)) as im:
            img_w, img_h = im.size
        prep_meta = {}

    with Image.open(BytesIO(ocr_bytes)) as pil_img:
        data = pytesseract.image_to_data(
            pil_img,
            lang=lang,
            output_type=Output.DICT,
            config="--oem 3 --psm 6",
        )

    grouped: dict[tuple[int, int], list[dict]] = defaultdict(list)
    n_items = len(data.get("text", []))
    for i in range(n_items):
        word = str(data["text"][i] or "").strip()
        try:
            conf_raw = float(data["conf"][i])
        except (ValueError, TypeError):
            conf_raw = -1.0
        if not word or conf_raw < 0:
            continue
        key = (int(data["block_num"][i]), int(data["par_num"][i]))
        grouped[key].append(
            {
                "text": word,
                "conf": conf_raw / 100.0,
                "left": int(data["left"][i]),
                "top": int(data["top"][i]),
                "right": int(data["left"][i]) + int(data["width"][i]),
                "bottom": int(data["top"][i]) + int(data["height"][i]),
                "line_num": int(data["line_num"][i]),
            }
        )

    blocks: list[RawBlock] = []
    for key in sorted(grouped.keys()):
        words = grouped[key]
        lines_map: dict[int, list[str]] = defaultdict(list)
        for w in words:
            lines_map[w["line_num"]].append(w["text"])
        para_text = "\n".join(" ".join(lines_map[ln]) for ln in sorted(lines_map)).strip()
        if not para_text:
            continue

        avg_conf = round(sum(w["conf"] for w in words) / len(words), 3)
        x0 = min(w["left"] for w in words)
        y0 = min(w["top"] for w in words)
        x1 = max(w["right"] for w in words)
        y1 = max(w["bottom"] for w in words)
        bbox = normalize_bbox(x0, y0, x1, y1, float(img_w), float(img_h))

        blocks.append(
            RawBlock(
                type="paragraph",
                text=para_text,
                bbox=bbox,
                extraction_method="ocr_tesseract",
                confidence=avg_conf,
                metadata={"word_count": len(words), **prep_meta},
            )
        )

        if avg_conf < LOW_OCR_CONFIDENCE_THRESHOLD:
            warnings.append(
                DocumentWarning(
                    code="uncertain_ocr_region",
                    message=(
                        f"Page {page_number} region {key} has low OCR confidence "
                        f"({avg_conf:.2f})."
                    ),
                    severity="warning",
                    page_number=page_number,
                )
            )

    blocks.sort(
        key=lambda blk: (
            blk.bbox.y0 if blk.bbox is not None else 0.0,
            blk.bbox.x0 if blk.bbox is not None else 0.0,
        )
    )
    return blocks, warnings


def parse_image_file(
    file_path: str | Path,
    *,
    document_id: str,
    file_type: str,
    role: DocumentRole = "faculty_material",
    sha256: str | None = None,
    output_dir: Path | None = None,
    save_assets: bool = False,
    lang: str = "eng",
) -> RawDocument:
    """Parse a PNG/JPG photo or scan, preserving the original image plus OCR text."""
    from PIL import Image, ImageOps

    path = Path(file_path)
    raw_bytes = path.read_bytes()

    with Image.open(BytesIO(raw_bytes)) as pil_img:
        oriented = ImageOps.exif_transpose(pil_img)
        width_px, height_px = oriented.size

    # Always keep the original image asset (even small sample images in unit tests).
    asset_store = AssetStore(
        document_id=document_id,
        output_dir=output_dir,
        min_width_px=1,
        min_height_px=1,
        save_files=save_assets,
    )
    full_bbox = normalize_bbox(0, 0, width_px, height_px, float(width_px), float(height_px))
    asset = asset_store.register_image(
        raw_bytes,
        ext=file_type,
        width_px=width_px,
        height_px=height_px,
        page_number=1,
        bbox=full_bbox,
        source="embedded",
    )

    blocks: list[RawBlock] = []
    if asset is not None:
        blocks.append(
            RawBlock(
                type="image",
                bbox=full_bbox,
                asset_id=asset.asset_id,
                extraction_method="ocr_tesseract",
                metadata={"width_px": width_px, "height_px": height_px},
            )
        )

    ocr_blocks, page_warnings = extract_ocr_blocks(
        raw_bytes,
        page_number=1,
        lang=lang,
        preprocess=True,
    )
    blocks.extend(ocr_blocks)

    return RawDocument(
        document_id=document_id,
        filename=path.name,
        file_type=file_type,
        role=role,
        sha256=sha256,
        pages=[
            RawPage(
                page_number=1,
                page_label="Image 1",
                dimensions=PageDimensions(
                    width=float(width_px),
                    height=float(height_px),
                    unit="px",
                ),
                is_scanned=True,
                blocks=blocks,
                warnings=page_warnings,
            )
        ],
        assets=asset_store.assets,
        metadata={"width_px": width_px, "height_px": height_px, "ocr_lang": lang},
    )
