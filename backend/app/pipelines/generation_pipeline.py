"""Resumable, section-wise Phase 10 study guide generation pipeline.

Directly callable for offline tests, local worker.py, or future Modal CPU workers.
Decoupled from PDF/DOCX rendering (Phase 11).
"""

from typing import Any

from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.exceptions import AppError, ServiceUnavailableError
from backend.app.core.logging import get_logger
from backend.app.generation.concept_generator import generate_concept_section
from backend.app.generation.content_planner import plan_guide_sections
from backend.app.generation.content_validator import validate_guide
from backend.app.generation.qa_generator import generate_qa_section
from backend.app.generation.visual_planner import build_visual_plan
from backend.app.models.generation import StudyGuide
from backend.app.models.job import JobAttempt, ProcessingJob
from backend.app.providers.ai_gateway import AIGateway
from backend.app.repositories import generation_repository as gen_repo
from backend.app.repositories import job_repository as job_repo

logger = get_logger(__name__)


class TokenBudgetExceededError(AppError):
    status_code = 429
    error_code = "token_budget_exceeded"


def _classify_generation_error(exc: Exception) -> tuple[str, bool]:
    if isinstance(exc, TokenBudgetExceededError):
        return exc.error_code, False
    if isinstance(exc, ServiceUnavailableError):
        return exc.error_code, True
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return "transient_network_error", True
    if isinstance(exc, ValueError):
        return "invalid_generation_input", False
    return f"generation_{type(exc).__name__.lower()}", False


def run_generation_pipeline(
    db: Session,
    *,
    guide: StudyGuide,
    job: ProcessingJob | None = None,
    attempt: JobAttempt | None = None,
    ai_gateway: AIGateway | None = None,
    fail_after_section: int | None = None,  # Optional test hook for crash/resume
) -> StudyGuide:
    """Plan, generate section-by-section with caching/checkpoints, validate, and save a StudyGuide."""
    settings = get_settings()
    try:
        guide.status = "generating"
        db.flush()

        selected_ids = list(guide.selected_topic_ids_json or []) or None
        planned = plan_guide_sections(
            db,
            workspace_id=guide.workspace_id,
            mode=guide.mode,
            grounding_mode=guide.grounding_mode,
            selected_topic_ids=selected_ids,
            max_sections=settings.generation_max_sections,
        )
        if not planned:
            raise ValueError("No topics found in this workspace. Run knowledge build (Phase 8) first.")

        if job is not None:
            job_repo.update_job_progress(
                db,
                job,
                stage="plan",
                progress_percent=10,
                checkpoint_patch={
                    "guide_id": guide.id,
                    "planned_sections": len(planned),
                },
            )
            db.commit()

        existing_sections = {
            s.section_order: s for s in gen_repo.list_guide_sections(db, guide_id=guide.id)
        }
        completed_orders: set[int] = set(
            (job.checkpoint_json or {}).get("completed_sections") or []
        ) if job is not None else set()

        gateway = ai_gateway
        if guide.use_llm and gateway is None:
            gateway = AIGateway()

        tokens_used = sum(s.tokens_used for s in existing_sections.values())
        generated_rows: list[dict[str, Any]] = []

        for idx, section in enumerate(planned, start=1):
            # Resume skip: reuse already persisted section from earlier attempt
            existing_row = existing_sections.get(section.section_order)
            if (
                existing_row is not None
                and section.section_order in completed_orders
                and existing_row.cache_key == section.cache_key
            ):
                generated_rows.append(
                    {
                        "section_order": existing_row.section_order,
                        "section_kind": existing_row.section_kind,
                        "content_markdown": existing_row.content_markdown,
                        "visual_plan_json": existing_row.visual_plan_json,
                    }
                )
                continue

            # Reuse workspace section cache whenever exact mode/grounding/evidence matches
            cached = gen_repo.find_cached_section(
                db,
                workspace_id=guide.workspace_id,
                cache_key=section.cache_key,
            )
            if cached is not None and cached.guide_id != guide.id:
                saved = gen_repo.upsert_guide_section(
                    db,
                    guide_id=guide.id,
                    workspace_id=guide.workspace_id,
                    topic_id=section.topic_id,
                    section_order=section.section_order,
                    unit_number=section.unit_number,
                    unit_name=section.unit_name,
                    topic_name=section.topic_name,
                    coverage_status=section.coverage_status,
                    section_kind=cached.section_kind,
                    content_markdown=cached.content_markdown,
                    citations=[s.to_dict() for s in section.evidence_sources],
                    visual_plan=list(cached.visual_plan_json or []),
                    qa_items=list(cached.qa_items_json or []),
                    warnings=list(cached.warnings_json or []),
                    cache_key=section.cache_key,
                    cache_hit=True,
                    tokens_used=0,
                )
            else:
                if guide.use_llm and tokens_used >= guide.token_budget:
                    raise TokenBudgetExceededError(
                        f"Token budget exceeded ({tokens_used}/{guide.token_budget})."
                    )

                visual_items = build_visual_plan(section)
                visual_dicts = [v.model_dump() for v in visual_items]

                if guide.mode == "qa":
                    gen_content = generate_qa_section(
                        section,
                        grounding_mode=guide.grounding_mode,
                        use_llm=guide.use_llm,
                        ai_gateway=gateway,
                        db=db,
                        owner_id=guide.owner_id,
                        workspace_id=guide.workspace_id,
                    )
                else:
                    gen_content = generate_concept_section(
                        section,
                        grounding_mode=guide.grounding_mode,
                        use_llm=guide.use_llm,
                        ai_gateway=gateway,
                        db=db,
                        owner_id=guide.owner_id,
                        workspace_id=guide.workspace_id,
                    )

                tokens_used += gen_content.tokens_used
                if guide.use_llm and tokens_used > guide.token_budget:
                    raise TokenBudgetExceededError(
                        f"Token budget exceeded ({tokens_used}/{guide.token_budget})."
                    )

                saved = gen_repo.upsert_guide_section(
                    db,
                    guide_id=guide.id,
                    workspace_id=guide.workspace_id,
                    topic_id=section.topic_id,
                    section_order=section.section_order,
                    unit_number=section.unit_number,
                    unit_name=section.unit_name,
                    topic_name=section.topic_name,
                    coverage_status=section.coverage_status,
                    section_kind=gen_content.section_kind,
                    content_markdown=gen_content.content_markdown,
                    citations=[s.to_dict() for s in section.evidence_sources],
                    visual_plan=visual_dicts,
                    qa_items=gen_content.qa_items,
                    warnings=gen_content.warnings,
                    cache_key=section.cache_key,
                    cache_hit=False,
                    tokens_used=gen_content.tokens_used,
                )

            completed_orders.add(section.section_order)
            guide.tokens_used = tokens_used
            generated_rows.append(
                {
                    "section_order": saved.section_order,
                    "section_kind": saved.section_kind,
                    "content_markdown": saved.content_markdown,
                    "visual_plan_json": saved.visual_plan_json,
                }
            )
            if job is not None:
                pct = 10 + int(80 * (idx / len(planned)))
                job_repo.update_job_progress(
                    db,
                    job,
                    stage="generating",
                    progress_percent=pct,
                    checkpoint_patch={
                        "guide_id": guide.id,
                        "completed_sections": sorted(completed_orders),
                        "tokens_used": tokens_used,
                    },
                )
            db.commit()

            if fail_after_section is not None and idx == fail_after_section:
                raise ServiceUnavailableError(f"Simulated transient failure after section {idx}")

        # Final strict validation across the entire guide
        report = validate_guide(
            planned,
            generated_rows,
            grounding_mode=guide.grounding_mode,
        )
        guide.validation_report_json = report.to_dict()
        guide.tokens_used = tokens_used
        if not report.is_valid:
            guide.status = "completed_with_warnings"
        elif report.warnings or report.missing_placeholders or report.thin_sections:
            guide.status = "completed_with_warnings"
        else:
            guide.status = "completed"

        if job is not None and attempt is not None:
            job_repo.mark_job_completed(
                db,
                job,
                attempt,
                checkpoint_patch={
                    "guide_id": guide.id,
                    "completed_sections": sorted(completed_orders),
                    "tokens_used": tokens_used,
                    "validation_valid": report.is_valid,
                },
            )
        db.commit()
        db.refresh(guide)
        logger.info(
            "Guide generation finished guide=%s mode=%s sections=%s tokens=%s status=%s",
            guide.id,
            guide.mode,
            len(generated_rows),
            tokens_used,
            guide.status,
        )
        return guide
    except Exception as exc:
        db.rollback()
        fresh_guide = gen_repo.get_guide_by_id(db, guide.id)
        code, retryable = _classify_generation_error(exc)
        if fresh_guide is not None:
            fresh_guide.status = "queued" if (retryable and job is not None and job.attempts < job.max_attempts) else "failed"
            fresh_guide.validation_report_json = {
                "is_valid": False,
                "errors": [str(exc)],
                "error_code": code,
            }
        if job is not None and attempt is not None:
            fresh_job = job_repo.get_job_by_id(db, job.id)
            if fresh_job is not None:
                attempts = job_repo.list_job_attempts(db, job.id)
                fresh_attempt = next((a for a in attempts if a.id == attempt.id), None)
                if fresh_attempt is not None:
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
        if fresh_guide is not None:
            return fresh_guide
        raise
