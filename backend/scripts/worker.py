"""Local background worker CLI claiming queued jobs from PostgreSQL.

Local dev usage (from PrepNexus root):
    .venv/bin/python -m backend.scripts.worker --once
    .venv/bin/python -m backend.scripts.worker --poll-interval 3.0

Production TODO (Render has only 512 MB RAM):
    Deploy a Modal CPU function (2 CPU, 2-4 GiB RAM, min_containers=0, with
    LibreOffice + Tesseract) that calls `run_ingestion_job(...)` directly.
"""

import argparse
import os
import socket
import sys
import time

from backend.app.core.config import get_settings
from backend.app.core.logging import get_logger
from backend.app.database.session import get_session_factory
from backend.app.pipelines.generation_pipeline import run_generation_pipeline
from backend.app.pipelines.ingestion_pipeline import run_ingestion_job
from backend.app.providers.storage.r2_client import get_r2_client
from backend.app.repositories import generation_repository as gen_repo
from backend.app.repositories import job_repository as job_repo

logger = get_logger(__name__)


def _default_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


def run_once(
    *,
    worker_id: str,
    job_type: str | None = None,
) -> bool:
    """Claim and process a single pending job. Returns True if a job was processed."""
    settings = get_settings()
    db = get_session_factory()()
    try:
        claimed = job_repo.claim_next_pending_job(
            db,
            worker_id=worker_id,
            job_type=job_type,
            stale_seconds=settings.ingestion_stale_seconds,
        )
        if claimed is None:
            db.commit()
            return False

        job, attempt = claimed
        db.commit()
        logger.info(
            "Claimed job=%s type=%s attempt=%s/%s doc=%s",
            job.id,
            job.job_type,
            job.attempts,
            job.max_attempts,
            job.document_id,
        )

        if job.job_type == "ingestion":
            storage = get_r2_client()
            result = run_ingestion_job(db, storage, job=job, attempt=attempt)
            logger.info(
                "Finished job=%s status=%s stage=%s progress=%s%%",
                result.id,
                result.status,
                result.stage,
                result.progress_percent,
            )
        elif job.job_type == "generation":
            guide_id = str((job.checkpoint_json or {}).get("guide_id") or "")
            guide = gen_repo.get_guide_by_id(db, guide_id) if guide_id else None
            if guide is None:
                job_repo.mark_job_failed(
                    db,
                    job,
                    attempt,
                    error_code="guide_not_found",
                    error_message=f"StudyGuide '{guide_id}' not found for generation job.",
                    retryable=False,
                )
                db.commit()
            else:
                res_guide = run_generation_pipeline(db, guide=guide, job=job, attempt=attempt)
                logger.info(
                    "Finished generation job=%s guide=%s status=%s tokens=%s",
                    job.id,
                    res_guide.id,
                    res_guide.status,
                    res_guide.tokens_used,
                )
        else:
            job_repo.mark_job_failed(
                db,
                job,
                attempt,
                error_code="unsupported_job_type",
                error_message=f"No handler registered for job_type='{job.job_type}'.",
                retryable=False,
            )
            db.commit()
        return True
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="PrepNexus background job worker.")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process at most one pending job and exit.",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=3.0,
        help="Seconds to sleep when no pending jobs are found.",
    )
    parser.add_argument(
        "--worker-id",
        type=str,
        default=_default_worker_id(),
        help="Worker identifier stored in locked_by and job_attempts.",
    )
    parser.add_argument(
        "--job-type",
        type=str,
        default=None,
        help="Optional job_type filter (ingestion, generation). Omit to claim any queued job.",
    )
    args = parser.parse_args()

    logger.info(
        "Starting worker id=%s mode=%s job_type=%s",
        args.worker_id,
        "once" if args.once else "poll",
        args.job_type,
    )

    if args.once:
        processed = run_once(worker_id=args.worker_id, job_type=args.job_type)
        print("Processed 1 job." if processed else "No pending jobs found.")
        return 0

    try:
        while True:
            processed = run_once(worker_id=args.worker_id, job_type=args.job_type)
            if not processed:
                time.sleep(max(0.5, args.poll_interval))
    except KeyboardInterrupt:
        logger.info("Worker %s shutting down cleanly.", args.worker_id)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
