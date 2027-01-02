"""Selective, cached vision analysis for extracted Document IR figures.

Runs independently after figure extraction:
- Filters irrelevant images (tiny icons, banners/dividers)
- Deduplicates identical images by SHA-256 within a document
- Reuses cached completed analyses within the same workspace
- Priority-ranks unique relevant figures and caps calls per doc (default 15)
- Marks overflow figures as 'skipped_cap' so they remain available in R2 for later on-demand analysis
"""

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any, Callable

from sqlalchemy.orm import Session

from backend.app.core.logging import get_logger
from backend.app.providers.ai_gateway import AIGateway
from backend.app.schemas.document_ir import (
    DocumentElement as IRElement,
    DocumentIR,
    VisualAsset,
)

logger = get_logger(__name__)

_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "vision.md"
_VISUAL_TYPES = frozenset({"image", "diagram"})
_TECHNICAL_CUE_RE = re.compile(
    r"\b(fig(?:ure)?|diagram|architecture|flowchart|flow|chart|graph|plot|circuit|"
    r"state|sequence|protocol|layer|uml|schema|block|tree|network|pipeline|timeline)\b",
    re.IGNORECASE,
)

MIN_VISION_DIMENSION_PX = 100
MIN_VISION_AREA_PX = 15_000
MAX_VISION_ASPECT_RATIO = 6.0


@dataclass
class VisionResult:
    ir_element_id: str
    status: str  # not_requested | completed | skipped_duplicate | skipped_irrelevant | skipped_cap | failed
    summary: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    cache_hit: bool = False


def load_vision_prompt() -> str:
    return _PROMPT_PATH.read_text(encoding="utf-8").strip()


def looks_like_decorative_clipart(image_bytes: bytes) -> tuple[bool, str | None]:
    """Detect transparent slide mascots / ultra-sparse decorative clipart cheaply via Pillow."""
    try:
        from io import BytesIO
        from PIL import Image

        with Image.open(BytesIO(image_bytes)) as img:
            small = img.convert("RGBA").resize((48, 48))
            raw = small.tobytes()
            total = len(raw) // 4
            transparent = 0
            white_or_clear = 0
            colored = 0
            for off in range(0, len(raw), 4):
                r, g, b, a = raw[off], raw[off + 1], raw[off + 2], raw[off + 3]
                if a < 20:
                    transparent += 1
                    white_or_clear += 1
                    continue
                if r > 240 and g > 240 and b > 240:
                    white_or_clear += 1
                if a >= 40 and (max(r, g, b) - min(r, g, b)) > 25:
                    colored += 1
            if total and (transparent / total) > 0.55:
                return True, f"mostly_transparent:{transparent / total:.2f}"
            # Low-saturation grayscale + high white ratio (classic 3D white mascot / bullet icon)
            if total and (white_or_clear / total) > 0.65 and (colored / total) < 0.03:
                return True, "low_entropy_clipart"
    except Exception:
        return False, None
    return False, None


def is_relevant_figure(asset: VisualAsset) -> tuple[bool, str | None]:
    """Heuristic filter to skip decorative icons, spacer lines, and extreme banners."""
    w = asset.width_px
    h = asset.height_px
    if w is not None and h is not None:
        if w < MIN_VISION_DIMENSION_PX or h < MIN_VISION_DIMENSION_PX:
            return False, f"too_small:{w}x{h}"
        if w * h < MIN_VISION_AREA_PX:
            return False, f"low_area:{w * h}"
        ratio = max(w / h, h / w)
        if ratio > MAX_VISION_ASPECT_RATIO:
            return False, f"extreme_aspect:{ratio:.2f}"
    return True, None


def score_figure_relevance(
    element: IRElement,
    asset: VisualAsset,
    *,
    linked_element_ids: set[str],
    caption_text_by_target: dict[str, str],
) -> tuple[float, int, str]:
    """Rank figures so the most informative diagrams are analyzed first under the cap."""
    score = 0.0
    if element.type == "diagram":
        score += 5.0
    if asset.source == "rendered_slide":
        score += 5.0
    elif asset.source == "page_crop":
        score += 2.0

    if element.id in linked_element_ids:
        score += 4.0

    combined_text = " ".join(
        part
        for part in [element.text or "", caption_text_by_target.get(element.id, "")]
        if part
    )
    if combined_text and _TECHNICAL_CUE_RE.search(combined_text):
        score += 2.0

    if asset.width_px and asset.height_px:
        area = asset.width_px * asset.height_px
        if area >= 300_000:
            score += 3.0
        elif area >= 120_000:
            score += 2.0
        elif area >= 50_000:
            score += 1.0

    # Tie-break deterministically by earlier page and element ID
    return (-score, element.page_number, element.id)


def _build_element_context_prompt(
    base_prompt: str,
    element: IRElement,
    caption_text: str | None,
) -> str:
    hints: list[str] = [f"Page/Slide: {element.page_number}"]
    if caption_text:
        hints.append(f"Caption: {caption_text.strip()[:400]}")
    elif element.text:
        hints.append(f"Nearby label/text: {element.text.strip()[:300]}")
    return f"{base_prompt}\n\nContext:\n" + "\n".join(hints)


def analyze_document_figures(
    doc_ir: DocumentIR,
    *,
    run_vision: bool = False,
    max_figures: int = 15,
    asset_bytes_loader: Callable[[VisualAsset], bytes] | None = None,
    ai_gateway: AIGateway | None = None,
    workspace_cache: dict[str, tuple[str, dict[str, Any]]] | None = None,
    db: Session | None = None,
    owner_id: str | None = None,
    workspace_id: str | None = None,
    on_figure_analyzed: Callable[[str, str, dict[str, Any]], None] | None = None,
) -> dict[str, VisionResult]:
    """Classify, deduplicate, cache-reuse, rank, and optionally analyze figures with Qwen3.5-9B."""
    assets_by_id = {asset.asset_id: asset for asset in doc_ir.assets}
    results: dict[str, VisionResult] = {}

    visual_elements: list[tuple[IRElement, VisualAsset]] = []
    for page in doc_ir.pages:
        for el in page.elements:
            if el.type not in _VISUAL_TYPES or not el.asset_id:
                continue
            asset = assets_by_id.get(el.asset_id)
            if asset is None:
                continue
            visual_elements.append((el, asset))

    if not run_vision:
        for el, _asset in visual_elements:
            results[el.id] = VisionResult(
                ir_element_id=el.id,
                status="not_requested",
                metadata={"reason": "run_vision_disabled"},
            )
        return results

    element_text_by_id = {
        el.id: (el.text or "") for page in doc_ir.pages for el in page.elements
    }
    linked_ids: set[str] = set()
    caption_text_by_target: dict[str, str] = {}
    for rel in doc_ir.relationships:
        linked_ids.add(rel.source_id)
        linked_ids.add(rel.target_id)
        if rel.type == "caption_of":
            caption = element_text_by_id.get(rel.source_id, "")
            if caption:
                caption_text_by_target[rel.target_id] = caption

    # First pass: filter irrelevant & intra-document duplicates
    seen_hashes: set[str] = set()
    candidates: list[tuple[IRElement, VisualAsset]] = []
    for el, asset in visual_elements:
        relevant, reason = is_relevant_figure(asset)
        if not relevant:
            results[el.id] = VisionResult(
                ir_element_id=el.id,
                status="skipped_irrelevant",
                metadata={"reason": reason or "filtered"},
            )
            continue

        if asset.sha256:
            if asset.sha256 in seen_hashes:
                results[el.id] = VisionResult(
                    ir_element_id=el.id,
                    status="skipped_duplicate",
                    metadata={"sha256": asset.sha256},
                )
                continue
            seen_hashes.add(asset.sha256)

        candidates.append((el, asset))

    # Rank unique relevant figures so best diagrams are analyzed within the cap
    candidates.sort(
        key=lambda pair: score_figure_relevance(
            pair[0],
            pair[1],
            linked_element_ids=linked_ids,
            caption_text_by_target=caption_text_by_target,
        )
    )

    cache = dict(workspace_cache or {})
    base_prompt = load_vision_prompt()
    analyzed_count = 0

    for el, asset in candidates:
        sha = asset.sha256
        # Cache hit within workspace or prior checkpoint costs 0 GPU calls and does not consume cap
        if sha and sha in cache:
            cached_summary, cached_meta = cache[sha]
            results[el.id] = VisionResult(
                ir_element_id=el.id,
                status="completed",
                summary=cached_summary,
                metadata={**cached_meta, "cache_hit": True},
                cache_hit=True,
            )
            continue

        if analyzed_count >= max(0, max_figures):
            results[el.id] = VisionResult(
                ir_element_id=el.id,
                status="skipped_cap",
                metadata={"cap": max_figures, "sha256": sha},
            )
            continue

        if ai_gateway is None or asset_bytes_loader is None:
            results[el.id] = VisionResult(
                ir_element_id=el.id,
                status="failed",
                metadata={"reason": "vision_client_not_configured"},
            )
            continue

        try:
            image_bytes = asset_bytes_loader(asset)
            is_clipart, clip_reason = looks_like_decorative_clipart(image_bytes)
            if is_clipart:
                results[el.id] = VisionResult(
                    ir_element_id=el.id,
                    status="skipped_irrelevant",
                    metadata={"reason": clip_reason or "clipart"},
                )
                continue
            prompt = _build_element_context_prompt(
                base_prompt,
                el,
                caption_text_by_target.get(el.id),
            )
            res = ai_gateway.analyze_image(
                image_bytes,
                prompt=prompt,
                mime_type=asset.mime_type or "image/png",
                task_type="vision_analysis",
                db=db,
                owner_id=owner_id,
                workspace_id=workspace_id,
            )
            meta = {
                "provider": res.provider,
                "model": res.model,
                "input_tokens": res.input_tokens,
                "output_tokens": res.output_tokens,
                "latency_ms": res.latency_ms,
                "cache_hit": False,
            }
            if sha:
                cache[sha] = (res.content, meta)
                if on_figure_analyzed is not None:
                    on_figure_analyzed(sha, res.content, meta)
            results[el.id] = VisionResult(
                ir_element_id=el.id,
                status="completed",
                summary=res.content,
                metadata=meta,
                cache_hit=False,
            )
            analyzed_count += 1
        except Exception as exc:
            logger.warning(
                "Vision analysis failed for element=%s sha=%s: %s",
                el.id,
                (sha or "")[:12],
                type(exc).__name__,
            )
            results[el.id] = VisionResult(
                ir_element_id=el.id,
                status="failed",
                metadata={"error": str(exc)[:300], "error_type": type(exc).__name__},
            )

    return results
