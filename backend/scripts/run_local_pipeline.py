"""Run the complete PrepNexus pipeline (Phases 2 -> 6 -> 7 -> 8 -> 9 -> 10 -> 11) on one local file.

Produces BOTH formats as real PDF + DOCX files under `local_data/pipeline_demo/` (git-ignored):
  - concept_guide.pdf / concept_guide.docx
  - qa_guide.pdf / qa_guide.docx
  - important_questions.pdf / important_questions.docx

Usage (from PrepNexus root):
  # Fast offline check (zero Modal GPU cost, uses local SQLite + local disk assets):
  .venv/bin/python -m backend.scripts.run_local_pipeline path/to/notes.pdf

  # Full live AI run (calls Modal Qwen3-Embedding-0.6B + Qwen3.5-9B from backend/.env):
  .venv/bin/python -m backend.scripts.run_local_pipeline path/to/notes.pdf --live-ai

  # Full live AI run INCLUDING diagram vision descriptions:
  .venv/bin/python -m backend.scripts.run_local_pipeline path/to/notes.pdf --live-ai --run-vision
"""

import argparse
import hashlib
import math
from pathlib import Path
import time

from sqlalchemy.orm import sessionmaker

from backend.app.database.base import Base
from backend.app.database.session import build_engine
from backend.app.models.document import Document
from backend.app.models.workspace import Profile, Workspace
from backend.app.pipelines.exam_pipeline import run_exam_analysis
from backend.app.pipelines.generation_pipeline import run_generation_pipeline
from backend.app.pipelines.ingestion_pipeline import run_ingestion_job
from backend.app.pipelines.knowledge_pipeline import build_workspace_knowledge
from backend.app.providers.ai_gateway import AIGateway
from backend.app.providers.storage.r2_client import StoredObjectInfo
from backend.app.rendering.docx_renderer import render_docx_bytes
from backend.app.rendering.document_assembler import (
    assemble_important_questions,
    assemble_study_guide,
)
from backend.app.rendering.pdf_renderer import render_pdf_bytes
from backend.app.repositories import generation_repository as gen_repo
from backend.app.repositories import job_repository as job_repo
from backend.app.repositories import question_repository as q_repo
from backend.app.schemas.inference import EmbeddingResult
from backend.app.utils.file_types import detect_file_type
from backend.app.utils.hashing import sha256_bytes


class LocalDiskStorage:
    """Drop-in local replacement for R2Client so demos never pollute your private R2 bucket."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = self.root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def generate_upload_url(self, object_key: str, *, content_type: str, expires_in: int) -> str:
        return f"file://{self._path(object_key)}"

    def generate_download_url(self, object_key: str, *, filename: str | None = None, expires_in: int) -> str:
        return f"file://{self._path(object_key)}"

    def head_object(self, object_key: str) -> StoredObjectInfo | None:
        p = self._path(object_key)
        if not p.is_file():
            return None
        return StoredObjectInfo(key=object_key, size_bytes=p.stat().st_size, content_type=None)

    def delete_object(self, object_key: str) -> None:
        p = self._path(object_key)
        if p.is_file():
            p.unlink()

    def get_object_bytes(self, object_key: str) -> bytes:
        return self._path(object_key).read_bytes()

    def put_object_bytes(
        self,
        object_key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> StoredObjectInfo:
        p = self._path(object_key)
        p.write_bytes(data)
        return StoredObjectInfo(key=object_key, size_bytes=len(data), content_type=content_type)


class DeterministicOfflineGateway:
    """Lightweight offline 512-dim hash embedder for dry-run checks without Modal calls."""

    def embed_texts(
        self,
        texts: list[str],
        *,
        input_type: str = "document",
        task_type: str = "embedding",
        db=None,
        owner_id=None,
        workspace_id=None,
    ) -> EmbeddingResult:
        vecs: list[list[float]] = []
        for text in texts:
            v = [0.0] * 512
            for tok in text.lower().split():
                h = int(hashlib.sha256(tok.encode("utf-8")).hexdigest()[:8], 16)
                v[h % 512] += 1.0
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            vecs.append([x / norm for x in v])
        return EmbeddingResult(
            embeddings=vecs,
            dimensions=512,
            model="offline-hash-dryrun",
            count=len(texts),
            input_type=input_type,  # type: ignore[arg-type]
            latency_ms=1.0,
        )


def _guess_mime(file_type: str) -> str:
    return {
        "pdf": "application/pdf",
        "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "ppt": "application/vnd.ms-powerpoint",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "txt": "text/plain",
        "md": "text/markdown",
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
    }.get(file_type, "application/octet-stream")


def run_demo(
    input_file: Path,
    *,
    output_dir: Path,
    live_ai: bool,
    run_vision: bool,
    subject_name: str,
    resume: bool = False,
) -> int:
    if not input_file.is_file():
        print(f"ERROR: File not found: {input_file}")
        return 1

    t0 = time.perf_counter()
    output_dir.mkdir(parents=True, exist_ok=True)
    db_path = output_dir / "demo_state.db"
    if not resume and db_path.exists():
        db_path.unlink()

    engine = build_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    storage = LocalDiskStorage(output_dir / "storage")

    file_bytes = input_file.read_bytes()
    file_type = detect_file_type(input_file.name)
    file_sha = sha256_bytes(file_bytes)
    owner_id = "demo-user"
    ws_id = "demo-ws"
    doc_id = f"doc-{file_sha[:10]}"
    obj_key = f"workspaces/{ws_id}/documents/{doc_id}/{input_file.name}"
    storage.put_object_bytes(obj_key, file_bytes, content_type=_guess_mime(file_type))

    gateway = AIGateway() if live_ai else DeterministicOfflineGateway()

    print(f"=== PrepNexus End-to-End Local Pipeline Check ===")
    print(f"Input file : {input_file} ({len(file_bytes) / 1024:.1f} KiB, type={file_type})")
    print(f"Mode       : {'LIVE AI (Modal/Groq)' if live_ai else 'DRY-RUN (offline deterministic, $0 cost)'}")
    print(f"Vision     : {'ON (max 15 relevant figures)' if (live_ai and run_vision) else 'OFF (figures still extracted)'}")
    print(f"Output dir : {output_dir.resolve()}\n")

    with SessionLocal() as db:
        if resume and db.get(Workspace, ws_id) is not None and db.get(Document, doc_id) is not None:
            print("[1/5] Ingestion SKIPPED (--resume reusing existing elements & vision cache!)")
        else:
            db.add(Profile(id=owner_id, email="demo@prepnexus.local", display_name="Demo Student"))
            db.add(Workspace(id=ws_id, owner_id=owner_id, subject_name=subject_name))
            db.add(
                Document(
                    id=doc_id,
                    workspace_id=ws_id,
                    owner_id=owner_id,
                    filename=input_file.name,
                    file_type=file_type,
                    mime_type=_guess_mime(file_type),
                    role="faculty_material",
                    status="uploaded",
                    object_key=obj_key,
                    size_bytes=len(file_bytes),
                    sha256=file_sha,
                )
            )
            job = job_repo.create_job(
                db,
                workspace_id=ws_id,
                owner_id=owner_id,
                document_id=doc_id,
                job_type="ingestion",
                run_vision=bool(live_ai and run_vision),
            )
            db.commit()

            # 1. Ingestion (Phases 2 + 6)
            claimed = job_repo.claim_next_pending_job(db, worker_id="local-demo", job_type="ingestion")
            assert claimed is not None
            db.commit()
            ing_job = run_ingestion_job(
                db,
                storage,
                job=claimed[0],
                attempt=claimed[1],
                ai_gateway=gateway if live_ai else None,  # type: ignore[arg-type]
            )
            if ing_job.status != "completed":
                print(f"FAIL ingestion: {ing_job.error_code} — {ing_job.error_message}")
                return 1
            cp = ing_job.checkpoint_json or {}
            print(
                f"[1/5] Ingestion OK      | pages={cp.get('page_count')} "
                f"elements={cp.get('persisted_element_count')} assets={len(cp.get('uploaded_assets') or {})} "
                f"vision={cp.get('vision_counts')}"
            )

        # 2. Indexing + Topics & Coverage (Phases 7 + 8)
        from backend.app.models.chunk import DocumentChunk
        from backend.app.models.topic import Topic

        existing_chunks = db.query(DocumentChunk).filter_by(workspace_id=ws_id).count()
        existing_topics = db.query(Topic).filter_by(workspace_id=ws_id).count()
        if resume and existing_chunks > 0 and existing_topics > 0:
            print(
                f"[2/5] Knowledge SKIPPED (--resume reusing {existing_chunks} chunks & {existing_topics} topics!)"
            )
        else:
            kb = build_workspace_knowledge(
                db,
                workspace_id=ws_id,
                owner_id=owner_id,
                ai_gateway=gateway,  # type: ignore[arg-type]
                use_llm=False,
                run_indexing=True,
            )
            cs = kb.coverage_summary
            print(
                f"[2/5] Knowledge OK      | chunks_embedded={kb.embedded_chunks} "
                f"topics={cs.total_topics} (COVERED={cs.covered}, THIN={cs.thin}, "
                f"VISUAL_ONLY={cs.visual_only}, MISSING={cs.missing})"
            )
            if cs.total_topics == 0:
                print("WARN: No heading topics were extracted from this file. Cannot generate guides.")
                return 1

        # 3. Important Questions (Phase 9 — practice questions when no past papers supplied)
        _pq_existing, iq_existing = q_repo.list_workspace_questions(db, workspace_id=ws_id)
        if resume and iq_existing:
            print(f"[3/5] Questions SKIPPED (--resume reusing {len(iq_existing)} ranked questions!)")
        else:
            q_res = run_exam_analysis(
                db,
                workspace_id=ws_id,
                owner_id=owner_id,
                use_llm=live_ai,
                max_practice_questions=10,
                ai_gateway=gateway if live_ai else None,  # type: ignore[arg-type]
            )
            print(
                f"[3/5] Questions OK      | historical={len(q_res.historical_questions)} "
                f"practice_labeled={len(q_res.practice_questions)}"
            )

        # 4. Generate BOTH Concept Guide & Q&A Guide (Phase 10 — 4-way batched + live progress!)
        for mode in ("concept", "qa"):
            guide = gen_repo.create_study_guide(
                db,
                workspace_id=ws_id,
                owner_id=owner_id,
                job_id=None,
                title=f"{subject_name} — {'Q&A' if mode == 'qa' else 'Concept'} Study Guide",
                mode=mode,
                grounding_mode="strict",
                use_llm=live_ai,
                selected_topic_ids=[],
                token_budget=250000,
            )
            db.commit()

            def _progress(done: int, total: int, topic_name: str, elapsed_s: float, tok: int, cache_hit: bool, _m: str = mode) -> None:
                tag = "CACHE" if cache_hit else f"{elapsed_s:.1f}s, {tok} tok"
                print(f"      [{_m.upper():7s}] {done}/{total} | {topic_name[:42]:42s} ({tag})", flush=True)

            done_g = run_generation_pipeline(
                db,
                guide=guide,
                ai_gateway=gateway if live_ai else None,  # type: ignore[arg-type]
                max_concurrency=8,
                on_progress=_progress,
            )
            secs = gen_repo.list_guide_sections(db, guide_id=done_g.id)
            assembled = assemble_study_guide(
                done_g,
                secs,
                subject_name=subject_name,
                storage=storage,
            )
            pdf_out = output_dir / f"{mode}_guide.pdf"
            docx_out = output_dir / f"{mode}_guide.docx"
            pdf_out.write_bytes(render_pdf_bytes(assembled))
            docx_out.write_bytes(render_docx_bytes(assembled))
            print(
                f"[4/5] {mode.upper():7s} guide OK | status={done_g.status} "
                f"sections={len(secs)} tokens={done_g.tokens_used} -> {pdf_out.name}, {docx_out.name}"
            )

        # 5. Export Important Questions PDF + DOCX (Phase 11)
        _pq, iq = q_repo.list_workspace_questions(db, workspace_id=ws_id)
        if iq:
            q_assembled = assemble_important_questions(
                iq, subject_name=subject_name, distinct_paper_count=0
            )
            (output_dir / "important_questions.pdf").write_bytes(render_pdf_bytes(q_assembled))
            (output_dir / "important_questions.docx").write_bytes(render_docx_bytes(q_assembled))
            print("[5/5] Export Q-Bank OK  | important_questions.pdf, important_questions.docx")

    engine.dispose()
    print(f"\nDONE in {time.perf_counter() - t0:.2f}s! Open files inside: {output_dir.resolve()}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Test full PrepNexus pipeline on one local PDF/PPT/PPTX/DOCX.")
    parser.add_argument("input_file", type=Path, help="Path to your local PDF, PPTX, PPT, DOCX, TXT, MD, or image.")
    parser.add_argument("--subject", type=str, default="Course Material", help="Title shown on cover page.")
    parser.add_argument("--output-dir", type=Path, default=Path("local_data/pipeline_demo"), help="Git-ignored output folder.")
    parser.add_argument("--live-ai", action="store_true", help="Call live Modal Qwen3-Embedding + Qwen3.5-9B (from backend/.env).")
    parser.add_argument("--run-vision", action="store_true", help="Enable vision descriptions (only with --live-ai; capped at 15 figures).")
    parser.add_argument("--resume", action="store_true", help="Reuse existing demo_state.db ingestion & vision results.")
    args = parser.parse_args()
    return run_demo(
        args.input_file,
        output_dir=args.output_dir,
        live_ai=args.live_ai,
        run_vision=args.run_vision,
        subject_name=args.subject,
        resume=args.resume,
    )


if __name__ == "__main__":
    raise SystemExit(main())
