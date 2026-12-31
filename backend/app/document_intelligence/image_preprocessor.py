"""Image preprocessing helpers (EXIF rotation, contrast, deskew) for OCR."""

from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any


@dataclass
class PreprocessedImage:
    """Result of preparing a photo or scanned page for OCR."""

    image_bytes: bytes
    width_px: int
    height_px: int
    rotated_deg: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


def _estimate_skew_angle(gray) -> float:
    import cv2
    import numpy as np

    _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    coords = np.column_stack(np.where(thresh > 0))
    if coords.shape[0] < 100:
        return 0.0

    # Downsample huge point sets so minAreaRect stays fast.
    if coords.shape[0] > 50000:
        step = max(1, coords.shape[0] // 50000)
        coords = coords[::step]

    angle = float(cv2.minAreaRect(coords[:, ::-1].astype(np.float32))[-1])
    if angle < -45.0:
        angle = -(90.0 + angle)
    elif angle > 45.0:
        angle = 90.0 - angle
    else:
        angle = -angle
    return angle


def _rotate_image(img, angle_deg: float):
    import cv2

    h, w = img.shape[:2]
    center = (w / 2.0, h / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    return cv2.warpAffine(
        img,
        matrix,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=255,
    )


def preprocess_image_bytes(
    image_bytes: bytes,
    *,
    deskew: bool = True,
    enhance_contrast: bool = True,
    max_skew_deg: float = 15.0,
    min_skew_deg: float = 0.5,
) -> PreprocessedImage:
    """Apply EXIF orientation fix, grayscale conversion, CLAHE contrast, and deskew."""
    import cv2
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(BytesIO(image_bytes)) as pil_img:
        oriented = ImageOps.exif_transpose(pil_img).convert("RGB")
        orig_w, orig_h = oriented.size
        rgb_arr = np.asarray(oriented)

    gray = cv2.cvtColor(rgb_arr, cv2.COLOR_RGB2GRAY)

    # Upscale small images lightly so Tesseract reads small exam fonts reliably.
    upscaled = False
    if gray.shape[1] < 1000 and gray.shape[0] < 1000:
        scale = 2.0
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        upscaled = True

    rotated_deg = 0.0
    if deskew:
        angle = _estimate_skew_angle(gray)
        if min_skew_deg <= abs(angle) <= max_skew_deg:
            gray = _rotate_image(gray, angle)
            rotated_deg = round(angle, 2)

    if enhance_contrast:
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        gray = clahe.apply(gray)
        gray = cv2.medianBlur(gray, 3) if min(gray.shape[:2]) >= 400 else gray

    ok, encoded = cv2.imencode(".png", gray)
    if not ok:
        raise RuntimeError("Failed to encode preprocessed image to PNG.")

    h, w = gray.shape[:2]
    return PreprocessedImage(
        image_bytes=encoded.tobytes(),
        width_px=int(w),
        height_px=int(h),
        rotated_deg=rotated_deg,
        metadata={
            "original_width_px": orig_w,
            "original_height_px": orig_h,
            "upscaled": upscaled,
            "rotated_deg": rotated_deg,
            "contrast_enhanced": enhance_contrast,
        },
    )


def preprocess_image_file(file_path: str | Path, **kwargs) -> PreprocessedImage:
    """Load an image file from disk and preprocess it for OCR."""
    return preprocess_image_bytes(Path(file_path).read_bytes(), **kwargs)
