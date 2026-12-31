"""Visual asset extraction, filtering, deduplication, and region cropping helpers."""

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from backend.app.schemas.document_ir import AssetSource, BoundingBox, VisualAsset

DEFAULT_MIN_ASSET_WIDTH_PX = 64
DEFAULT_MIN_ASSET_HEIGHT_PX = 64

_EXT_TO_MIME: dict[str, str] = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "bmp": "image/bmp",
    "gif": "image/gif",
    "tiff": "image/tiff",
    "tif": "image/tiff",
}


def normalize_bbox(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    page_width: float,
    page_height: float,
) -> BoundingBox | None:
    """Convert raw coordinates into clamped normalized [0.0, 1.0] BoundingBox."""
    if page_width <= 0 or page_height <= 0:
        return None
    nx0 = max(0.0, min(1.0, x0 / page_width))
    ny0 = max(0.0, min(1.0, y0 / page_height))
    nx1 = max(0.0, min(1.0, x1 / page_width))
    ny1 = max(0.0, min(1.0, y1 / page_height))
    if nx1 < nx0:
        nx0, nx1 = nx1, nx0
    if ny1 < ny0:
        ny0, ny1 = ny1, ny0
    return BoundingBox(
        x0=round(nx0, 4),
        y0=round(ny0, 4),
        x1=round(nx1, 4),
        y1=round(ny1, 4),
    )


def bbox_overlap_ratio(a: BoundingBox, b: BoundingBox) -> float:
    """Fraction of box `a`'s area covered by intersection with box `b`."""
    ix0 = max(a.x0, b.x0)
    iy0 = max(a.y0, b.y0)
    ix1 = min(a.x1, b.x1)
    iy1 = min(a.y1, b.y1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter_area = (ix1 - ix0) * (iy1 - iy0)
    area_a = (a.x1 - a.x0) * (a.y1 - a.y0)
    if area_a <= 0:
        return 0.0
    return inter_area / area_a


@dataclass
class AssetStore:
    """Saves extracted images once per SHA-256 hash and filters tiny decorative icons."""

    document_id: str
    output_dir: Path | None = None
    min_width_px: int = DEFAULT_MIN_ASSET_WIDTH_PX
    min_height_px: int = DEFAULT_MIN_ASSET_HEIGHT_PX
    save_files: bool = False
    assets: list[VisualAsset] = field(default_factory=list)
    _by_sha256: dict[str, VisualAsset] = field(default_factory=dict)
    _counter: int = 0
    skipped_small: int = 0
    deduplicated: int = 0

    def register_image(
        self,
        image_bytes: bytes,
        *,
        ext: str,
        width_px: int | None,
        height_px: int | None,
        page_number: int,
        bbox: BoundingBox | None,
        source: AssetSource = "embedded",
    ) -> VisualAsset | None:
        """Filter tiny icons, deduplicate repeated images, and optionally write to disk."""
        if (
            (width_px is not None and width_px < self.min_width_px)
            or (height_px is not None and height_px < self.min_height_px)
        ):
            self.skipped_small += 1
            return None

        sha = hashlib.sha256(image_bytes).hexdigest()
        existing = self._by_sha256.get(sha)
        if existing is not None:
            self.deduplicated += 1
            return None

        self._counter += 1
        norm_ext = ext.lower().lstrip(".") or "png"
        if norm_ext == "jpeg":
            norm_ext = "jpg"
        asset_id = f"{self.document_id}_img_{self._counter}"
        filename = f"p{page_number}_img{self._counter}.{norm_ext}"

        if self.save_files and self.output_dir is not None:
            asset_dir = self.output_dir / "extracted" / self.document_id
            asset_dir.mkdir(parents=True, exist_ok=True)
            full_path = asset_dir / filename
            full_path.write_bytes(image_bytes)
            local_path = str(full_path)
        else:
            local_path = f"extracted/{self.document_id}/{filename}"

        asset = VisualAsset(
            asset_id=asset_id,
            local_path=local_path,
            mime_type=_EXT_TO_MIME.get(norm_ext, "image/png"),
            width_px=width_px if width_px and width_px > 0 else None,
            height_px=height_px if height_px and height_px > 0 else None,
            page_number=page_number,
            bbox=bbox,
            source=source,
            sha256=sha,
        )
        self.assets.append(asset)
        self._by_sha256[sha] = asset
        return asset


def crop_pdf_region(
    pdf_page,
    bbox: BoundingBox,
    *,
    dpi: int = 150,
) -> tuple[bytes, int, int]:
    """Render a normalized PDF page region to PNG bytes for compound diagrams."""
    import pymupdf

    rect = pdf_page.rect
    clip = pymupdf.Rect(
        bbox.x0 * rect.width,
        bbox.y0 * rect.height,
        bbox.x1 * rect.width,
        bbox.y1 * rect.height,
    )
    scale = dpi / 72.0
    pix = pdf_page.get_pixmap(clip=clip, matrix=pymupdf.Matrix(scale, scale), alpha=False)
    return pix.tobytes("png"), pix.width, pix.height
