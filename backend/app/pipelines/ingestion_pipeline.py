"""Stateless, resumable Phase 6 ingestion pipeline.

Designed to run identically in:
- Local dev via `backend/scripts/worker.py`
- Production (TODO later) inside a Modal CPU worker (2 CPU, 2-4 GiB RAM, min_containers=0)
so Render's 512 MB RAM web server never executes LibreOffice, Tesseract OCR, OpenCV, or PDF parsing.
"""

import hashlib
import tempfile
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.exceptions import ServiceUnavailableError
from backend.app.core.logging import get_logger
from backend.app.document_intelligence.pipeline import process_document
from backend.app.document_intelligence.vision_analysis import (
    VisionResult,
    analyze_document_figures,
)
from backend.app.models.document import Document
from backend.app.models.element import DocumentElement as ORMElement
from backend.app.models.job import JobAttempt, ProcessingJob
from backend.app.providers.ai_gateway import AIGateway
from backend.app.providers.storage.r2_client import ObjectStorageClient
from backend.app.repositories import document_repository as doc_repo
from backend.app.repositories import job_repository as job_repo
from backend.app.schemas.document_ir import (
    DocumentIR,
    DocumentRole,
    ElementRelationship,
    VisualAsset,
)
from backend.app.utils.file_types import UnsupportedFileTypeError

logger = get_logger(__name__)

_VALID_ROLES = {"faculty_material", "past_paper", "syllabus"}


def build_asset_object_key(workspace_id: str, document_id: str, sha256: str) -> str:
    """Private R2 path agreed for extracted document figures/diagrams."""
    return f"workspaces/{workspace_id}/documents/{document_id}/assets/{sha256}.png"


def _compute_bytes_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _to_png_bytes(raw: bytes, mime_type: str) -> bytes:
    """Ensure bytes stored at a .png key are genuine PNG bytes."""
    if mime_type == "image/png" or raw[:8] == b"\x89PNG\r\n\x1a\n":
        return raw
    try:
        from io import BytesIO
        from PIL import Image

        with Image.open(BytesIO(raw)) as img:
            buf = BytesIO()
            img.convert("RGBA" if img.mode in ("RGBA", "LA", "P") else "RGB").save(
                buf, format="PNG"
            )
            return buf.getvalue()
    except Exception:
        return raw


def _classify_exception(exc: Exception) -> tuple[str, bool]:
    """Return (error_code, retryable). Retry ONLY transient infrastructure/network errors."""
    if isinstance(exc, ServiceUnavailableError):
        return exc.error_code, True
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return "transient_network_error", True
    if isinstance(exc, UnsupportedFileTypeError):
        return "unsupported_file_type", False
    if isinstance(exc, FileNotFoundError):
        return "source_object_missing", False
    if isinstance(exc, ValueError):
        return "invalid_document", False
    if isinstance(exc, OSError):
        return "transient_io_error", True
    return f"unexpected_{type(exc).__name__.lower()}", False


def _load_workspace_vision_cache(
    db: Session,
    *,
    workspace_id: str,
    hashes: set[str],
    checkpoint_cache: dict[str, Any],
) -> dict[str, tuple[str, dict[str, Any]]]:
    """Combine prior checkpoint vision cache with completed elements in the same workspace."""
    cache: dict[str, tuple[str, dict[str, Any]]] = {}
    for sha, entry in (checkpoint_cache or {}).items():
        if isinstance(entry, dict) and entry.get("summary"):
            cache[sha] = (str(entry["summary"]), dict(entry.get("metadata") or {}))

    missing = hashes - set(cache.keys())
    if missing:
        rows = (
            db.execute(
                select(ORMElement).where(
                    ORMElement.workspace_id == workspace_id,
                    ORMElement.asset_sha256.in_(missing),
                    ORMElement.vision_status == "completed",
                    ORMElement.vision_summary.is_not(None),
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            if row.asset_sha256 and row.vision_summary:
                cache[row.asset_sha256] = (
                    row.vision_summary,
                    dict(row.vision_metadata_json or {}),
                )
    return cache


def _mark_stage_done(checkpoint: dict[str, Any], stage_name: str) -> dict[str, Any]:
    done = list(checkpoint.get("completed_stages") or [])
    if stage_name not in done:
        done.append(stage_name)
    return {"completed_stages": done}


def _persist_elements_idempotently(
    db: Session,
    *,
    doc: Document,
    doc_ir: DocumentIR,
    uploaded_asset_keys: dict[str, str],
    vision_results: dict[str, VisionResult],
) -> int:
    """Upsert Document IR elements keyed by (document_id, ir_element_id) with zero duplicates."""
    assets_by_id = {asset.asset_id: asset for asset in doc_ir.assets}
    rels_by_source: dict[str, list[ElementRelationship]] = {}
    rels_by_target: dict[str, list[ElementRelationship]] = {}
    for rel in doc_ir.relationships:
        rels_by_source.setdefault(rel.source_id, []).append(rel)
        rels_by_target.setdefault(rel.target_id, []).append(rel)

    existing_rows = (
        db.execute(select(ORMElement).where(ORMElement.document_id == doc.id))
        .scalars()
        .all()
    )
    existing_by_ir_id = {row.ir_element_id: row for row in existing_rows}
    seen_ir_ids: set[str] = set()
    reading_order = 0

    for page in doc_ir.pages:
        for el in page.elements:
            reading_order += 1
            seen_ir_ids.add(el.id)
            asset: VisualAsset | None = assets_by_id.get(el.asset_id) if el.asset_id else None
            sha = asset.sha256 if asset is not None else None
            asset_key = (
                uploaded_asset_keys.get(sha)
                if (sha and sha in uploaded_asset_keys)
                else (asset.storage_key if asset else None)
            )
            vision = vision_results.get(el.id)

            rel_payload = [
                {
                    "direction": "outgoing",
                    "type": r.type,
                    "source_id": r.source_id,
                    "target_id": r.target_id,
                    "confidence": r.confidence,
                    "reason": r.reason,
                }
                for r in rels_by_source.get(el.id, [])
            ] + [
                {
                    "direction": "incoming",
                    "type": r.type,
                    "source_id": r.source_id,
                    "target_id": r.target_id,
                    "confidence": r.confidence,
                    "reason": r.reason,
                }
                for r in rels_by_target.get(el.id, [])
            ]

            bbox_dict = el.bbox.model_dump() if el.bbox is not None else None
            table_dict = el.table.model_dump() if el.table is not None else None
            meta_dict = dict(el.metadata or {})
            meta_dict["extraction_method"] = el.extraction_method
            if el.heading_level is not None:
                meta_dict["heading_level"] = el.heading_level
            if el.language is not None:
                meta_dict["language"] = el.language

            row = existing_by_ir_id.get(el.id)
            if row is None:
                row = ORMElement(
                    document_id=doc.id,
                    workspace_id=doc.workspace_id,
                    owner_id=doc.owner_id,
                    ir_element_id=el.id,
                )
                db.add(row)

            row.parent_ir_element_id = el.parent_id
            row.element_type = el.type
            row.page_number = el.page_number
            row.reading_order = reading_order
            row.bbox_json = bbox_dict
            row.text = el.text
            row.table_json = table_dict
            row.asset_sha256 = sha
            row.asset_key = asset_key
            row.asset_mime_type = "image/png" if asset_key else (asset.mime_type if asset else None)
            row.asset_width = asset.width_px if asset else None
            row.asset_height = asset.height_px if asset else None
            row.ocr_confidence = el.confidence
            row.relationships_json = rel_payload
            row.metadata_json = meta_dict

            if vision is not None:
                # Never overwrite a previously completed vision summary with 'not_requested'
                if not (row.vision_status == "completed" and vision.status == "not_requested"):
                    row.vision_status = vision.status
                    if vision.summary is not None:
                        row.vision_summary = vision.summary
                    if vision.metadata:
                        row.vision_metadata_json = vision.metadata

    # Remove stale rows from older document parses (if any)
    for ir_id, row in existing_by_ir_id.items():
        if ir_id not in seen_ir_ids:
            db.delete(row)

    db.flush()
    return reading_order


def run_ingestion_job(
    db: Session,
    storage: ObjectStorageClient,
    *,
    job: ProcessingJob,
    attempt: JobAttempt,
    ai_gateway: AIGateway | None = None,
    max_vision_figures: int | None = None,
    fail_after_stage: str | None = None,  # Optional test hook for crash/resume tests
) -> ProcessingJob:
    """Execute one claimed ingestion job with per-stage checkpoints and temp cleanup."""
    settings = get_settings()
    cap = (
        settings.ingestion_max_vision_figures
        if max_vision_figures is None
        else max_vision_figures
    )

    if not job.document_id:
        job_repo.mark_job_failed(
            db,
            job,
            attempt,
            error_code="missing_document_id",
            error_message="Ingestion job has no document_id.",
            retryable=False,
        )
        db.commit()
        return job

    doc = doc_repo.get_document_by_id(db, job.document_id)
    if doc is None or doc.status == "deleted":
        job_repo.mark_job_failed(
            db,
            job,
            attempt,
            error_code="document_not_found",
            error_message=f"Document '{job.document_id}' does not exist or was deleted.",
            retryable=False,
        )
        db.commit()
        return job

    try:
        with tempfile.TemporaryDirectory(prefix="prepnexus_ingest_") as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            local_input = tmp_dir / Path(doc.filename).name
            asset_out_dir = tmp_dir / "out"

            # Stage 1: Download source object from private R2
            job_repo.update_job_progress(db, job, stage="download", progress_percent=10)
            db.commit()
            raw_bytes = storage.get_object_bytes(doc.object_key)
            if not raw_bytes:
                raise FileNotFoundError(f"Empty or missing object: {doc.object_key}")
            local_input.write_bytes(raw_bytes)
            doc_sha256 = _compute_bytes_sha256(raw_bytes)
            if not doc.sha256:
                doc.sha256 = doc_sha256

            job_repo.update_job_progress(
                db,
                job,
                stage="download",
                progress_percent=20,
                checkpoint_patch={
                    **_mark_stage_done(job.checkpoint_json, "download"),
                    "document_sha256": doc_sha256,
                    "source_bytes": len(raw_bytes),
                },
            )
            db.commit()
            if fail_after_stage == "download":
                raise ServiceUnavailableError("Simulated failure after download")

            # Stage 2: Parse into validated Document IR (PyMuPDF/pdfplumber/PPTX/LibreOffice/OCR)
            job_repo.update_job_progress(db, job, stage="parse", progress_percent=35)
            db.commit()
            role: DocumentRole = (
                doc.role if doc.role in _VALID_ROLES else "faculty_material"  # type: ignore[assignment]
            )
            doc_ir, report = process_document(
                local_input,
                role=role,
                document_id=doc.id,
                output_dir=asset_out_dir,
                save_output=True,
            )
            # Ensure every asset carries a deterministic sha256
            asset_bytes_by_id: dict[str, bytes] = {}
            updated_assets: list[VisualAsset] = []
            for asset in doc_ir.assets:
                asset_path = Path(asset.local_path)
                if not asset_path.is_file():
                    updated_assets.append(asset)
                    continue
                raw_asset = asset_path.read_bytes()
                png_bytes = _to_png_bytes(raw_asset, asset.mime_type)
                sha = asset.sha256 or _compute_bytes_sha256(png_bytes)
                asset_bytes_by_id[asset.asset_id] = png_bytes
                updated_assets.append(asset.model_copy(update={"sha256": sha}))
            doc_ir = doc_ir.model_copy(update={"assets": updated_assets})

            element_count = sum(len(p.elements) for p in doc_ir.pages)
            job_repo.update_job_progress(
                db,
                job,
                stage="parse",
                progress_percent=50,
                checkpoint_patch={
                    **_mark_stage_done(job.checkpoint_json, "parse"),
                    "page_count": doc_ir.page_count,
                    "parsed_element_count": element_count,
                    "asset_count": len(doc_ir.assets),
                    "ir_valid": report.is_valid,
                    "warning_count": len(doc_ir.warnings),
                },
            )
            db.commit()
            if fail_after_stage == "parse":
                raise ServiceUnavailableError("Simulated failure after parse")

            # Stage 3: Upload extracted figures to private R2 (skips hashes already uploaded)
            job_repo.update_job_progress(db, job, stage="upload_assets", progress_percent=60)
            db.commit()
            uploaded_asset_keys: dict[str, str] = dict(
                (job.checkpoint_json or {}).get("uploaded_assets") or {}
            )
            for asset in doc_ir.assets:
                if not asset.sha256 or asset.asset_id not in asset_bytes_by_id:
                    continue
                if asset.sha256 in uploaded_asset_keys:
                    continue
                key = build_asset_object_key(doc.workspace_id, doc.id, asset.sha256)
                storage.put_object_bytes(
                    key,
                    asset_bytes_by_id[asset.asset_id],
                    content_type="image/png",
                )
                uploaded_asset_keys[asset.sha256] = key

            job_repo.update_job_progress(
                db,
                job,
                stage="upload_assets",
                progress_percent=72,
                checkpoint_patch={
                    **_mark_stage_done(job.checkpoint_json, "upload_assets"),
                    "uploaded_assets": uploaded_asset_keys,
                },
            )
            db.commit()
            if fail_after_stage == "upload_assets":
                raise ServiceUnavailableError("Simulated failure after upload_assets")

            # Stage 4: Selective, cached vision analysis (independent of figure extraction)
            job_repo.update_job_progress(db, job, stage="vision", progress_percent=80)
            db.commit()
            vision_cache_cp: dict[str, Any] = dict(
                (job.checkpoint_json or {}).get("vision_cache") or {}
            )
            asset_hashes = {a.sha256 for a in doc_ir.assets if a.sha256}
            workspace_cache = _load_workspace_vision_cache(
                db,
                workspace_id=doc.workspace_id,
                hashes=asset_hashes,
                checkpoint_cache=vision_cache_cp,
            )

            def _on_figure_analyzed(sha: str, summary: str, meta: dict[str, Any]) -> None:
                vision_cache_cp[sha] = {"summary": summary, "metadata": meta}
                job_repo.update_job_progress(
                    db,
                    job,
                    stage="vision",
                    progress_percent=85,
                    checkpoint_patch={"vision_cache": dict(vision_cache_cp)},
                )
                db.commit()

            gateway = ai_gateway
            if job.run_vision and gateway is None:
                gateway = AIGateway()

            vision_results = analyze_document_figures(
                doc_ir,
                run_vision=job.run_vision,
                max_figures=cap,
                asset_bytes_loader=lambda a: asset_bytes_by_id[a.asset_id],
                ai_gateway=gateway,
                workspace_cache=workspace_cache,
                db=db,
                owner_id=doc.owner_id,
                workspace_id=doc.workspace_id,
                on_figure_analyzed=_on_figure_analyzed,
            )

            vision_counts: dict[str, int] = {}
            for vr in vision_results.values():
                vision_counts[vr.status] = vision_counts.get(vr.status, 0) + 1

            job_repo.update_job_progress(
                db,
                job,
                stage="vision",
                progress_percent=88,
                checkpoint_patch={
                    **_mark_stage_done(job.checkpoint_json, "vision"),
                    "vision_counts": vision_counts,
                    "vision_cache": vision_cache_cp,
                },
            )
            db.commit()
            if fail_after_stage == "vision":
                raise ServiceUnavailableError("Simulated failure after vision")

            # Stage 5: Idempotent persistence of Document IR elements into PostgreSQL
            job_repo.update_job_progress(db, job, stage="persist", progress_percent=92)
            db.commit()
            persisted_count = _persist_elements_idempotently(
                db,
                doc=doc,
                doc_ir=doc_ir,
                uploaded_asset_keys=uploaded_asset_keys,
                vision_results=vision_results,
            )
            job_repo.mark_job_completed(
                db,
                job,
                attempt,
                checkpoint_patch={
                    **_mark_stage_done(job.checkpoint_json, "persist"),
                    "persisted_element_count": persisted_count,
                },
            )
            db.commit()
            logger.info(
                "Ingestion completed job=%s doc=%s elements=%s assets=%s vision=%s",
                job.id,
                doc.id,
                persisted_count,
                len(uploaded_asset_keys),
                vision_counts,
            )
            return job
    except Exception as exc:
        db.rollback()
        # Re-fetch rows cleanly after rollback before recording failure
        fresh_job = job_repo.get_job_by_id(db, job.id)
        if fresh_job is not None:
            attempts = job_repo.list_job_attempts(db, job.id)
            fresh_attempt = next((a for a in attempts if a.id == attempt.id), None)
            if fresh_attempt is None and attempts:
                fresh_attempt = attempts[-1]
            if fresh_attempt is not None:
                code, retryable = _classify_exception(exc)
                job_repo.mark_job_failed(
                    db,
                    fresh_job,
                    fresh_attempt,
                    error_code=code,
                    error_message=str(exc) or type(exc).__name__,
                    retryable=retryable,
                    stage_reached=fresh_job.stage,
                )
                db.commit()
                logger.warning(
                    "Ingestion failed job=%s doc=%s stage=%s code=%s retryable=%s status=%s",
                    fresh_job.id,
                    job.document_id,
                    fresh_attempt.stage_reached,
                    code,
                    retryable,
                    fresh_job.status,
                )
                return fresh_job
        raise
