# Progress

## Finalized Modal Architecture
Two Modal models:
- **Embeddings:** `Qwen/Qwen3-Embedding-0.6B` (CPU, **512-dim** Matryoshka, L2-normalized)
- **Text + Vision:** single `Qwen/Qwen3.5-9B` (GPU, multimodal, horizontal scaling via Modal replicas under heavy load)

## Completed & Verified — Phase 1A: Embedding Endpoint (2026-12-30)
- **Model & revision:** `Qwen/Qwen3-Embedding-0.6B` @ `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`
- **Volume cache:** `prepnexus-model-cache` at `/models/qwen3-embedding-0.6b/97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3` (`1151.6 MiB`, committed)
- **Compute config:** CPU `2.0` cores, `4096` MiB RAM, no GPU, `min_containers=0`, `max_containers=1`, `scaledown_window=60`s, `max_inputs=1`, `MAX_BATCH_SIZE=16`
- **Auth:** Modal Proxy Auth (`requires_proxy_auth=True`, scoped proxy token allowed on `main`)
- **Shape & norm check:** `python3 modal_services/check_embedding.py response.json` → passed (`512` finite L2-normalized floats)
- **Latency:** first request `1543.3 ms`; warm single query `354.22 ms`; warm batch of 3 documents `255.85 ms`
- **Semantic quality (query: `"Explain TCP three-way handshake"`):**
  - `TCP ... SYN, SYN-ACK, and ACK`: cosine **`0.6140`**
  - `HTTP ... reliable transport layer`: cosine **`0.4193`**
  - `Photosynthesis ... plant leaves`: cosine **`0.0419`**
- **Validation checks:** empty batch → `HTTP 400`; unauthenticated request → `HTTP 401`
- **Cost:** To record from Modal billing dashboard after usage settles
- **Outcome:** Passed all Phase 1A checks.

## Completed & Verified — Phase 1B: Multimodal Text, Thinking & Vision (2026-12-30)
- **Model:** `RedHatAI/Qwen3.5-9B-FP8-dynamic` (served as `qwen3.5-9b`, vLLM `0.36.0`, `CutlassFp8LinearKernel` + `FLASH_ATTN` + `GDN_ATTN`)
- **GPU config:** Fallback `['L4', 'L40S']`; first run scheduled on **L40S (44.44 GiB)** due to temporary L4 shortage
- **Auth:** Modal Proxy Auth (`requires_proxy_auth=True`) — unauthenticated `/v1/models` → `HTTP 401`
- **VRAM footprint:** `13.67 GiB` weights/non-torch + `1.26 GiB` peak activation + `0.62 GiB` CUDA graphs = **`15.55 GiB` total** (fits on 24 GB L4 too)
  - On L40S: `24.19 GiB` KV cache (`593,273` tokens, `36.21x` concurrency at 16,384 context)
- **Text mode (thinking OFF default):**
  - Cold start: `9.46s` weight load, `127.80s` engine init/warmup/CUDA graphs, `201.98s` total client round-trip (via `303` redirect)
  - Generation execution: **`2.70s`** for `115` tokens (`~42.6 tok/s`)
  - `reasoning_tokens: 0`, accurate TCP 3-way handshake summary
- **Thinking mode opt-in (`enable_thinking: true`):**
  - HTTP `200`, `179.87s` client round-trip; `reasoning_tokens: 800 / 800` exhausted `max_tokens=800`, leaving `content: None`
  - **Key engineering rule:** Keep `enable_thinking: false` by default; whenever opting in for hard reasoning/numerical tasks, set `max_tokens >= 2048–4096` and validate non-empty `content`.
- **Vision / diagram mode (real CS RPC Architecture diagram):**
  - HTTP `200`, `167.74s` client round-trip (verify exact warm `execution` time from logs), `prompt_tokens: 438`, `completion_tokens: 400`, `reasoning_tokens: 0`
  - Quality: **Strong** — identified RPC mechanism, `Client Machine`, `Client`, `Client stub`, `RPC Runtime`, `Call`, `Return`, `Pack`, `Unpack`, and `wait` with uncertainty flagging; truncated before `[Server Machine]` only due to `max_tokens=400`.
  - **Key engineering rule:** Use `max_tokens=1024–1500` for full diagram analysis in Phase 6 (`vision_analysis.py`).
- **Cost:** To record from Modal billing dashboard after usage settles

## Completed & Verified — Phase 2: Document Intelligence (2026-12-31, branch `feat/phase-2-document-intelligence`)
- **Step 2.1 (`3570cb2`):** Document IR v1.0 spec (`docs/DOCUMENT_IR.md`), Pydantic v2 schemas (`backend/app/schemas/document_ir.py`), normalized `[0.0, 1.0]` bounding boxes, integrity validator (`validation.py`).
- **Step 2.2 (`3e563f1`):** File type routing (`file_types.py`), normalizer with cross-page heading hierarchy (`normalize.py`), `TXT` & `Markdown` (`markdown-it-py 4.4.0`) parser (`text_parser.py`), single-document pipeline (`pipeline.py`), CLI inspector (`backend/scripts/inspect_document.py`).
- **Step 2.3 (`ffdcf7a`):** `visuals.py` (`AssetStore` min `64×64 px` + SHA-256 dedup + PDF region crop), rule-based `relationships.py` (`caption_of`, `references`, `explains`, `continues`, `illustrates`), digital PDF parser (`pymupdf 2.3` + `pdfplumber 0.11.11`, overlap suppression, scanned-page detection).
- **Step 2.4 (`ef882b3`):** PPTX slide parser (`python-pptx 1.0.2`) preserving slide numbers, headings, bullets, captions, tables, images, speaker notes, and grouped/connector diagram warnings.
- **Step 2.5 (`5d87110`):** OpenCV image preprocessing (`image_preprocessor.py`: EXIF, grayscale, upscaling, deskew, CLAHE), Tesseract OCR (`ocr.py`, verified with `tesseract 5.5.6`), image parser preserving original assets, automatic OCR on scanned PDF pages.
- **Step 2.6:** DOCX parser (`python-docx 1.2.0`, body-order paragraphs/tables/lists/captions/images) + LibreOffice converter (`office_converter.py`, verified with `LibreOffice 26.8.4.1`) for legacy `.ppt → .pptx` and automatic slide PNG rendering for grouped/multi-connector PPTX diagrams.
- **Tests:** `pytest backend/tests/test_document_ir.py backend/tests/test_parsers.py -v` → **17/17 passed in `3.21s`** (including live Tesseract OCR and live LibreOffice rendering).

## Completed & Verified — Phase 3: Backend Foundation (2027-01-01, merged to `main` at `3f835e5`)
- **Step 3.1 (`4fe1f10`):** Core `config.py` (normalizes `postgresql://` → `postgresql+psycopg://`), safe `logging.py`, consistent JSON `exceptions.py`, SQLAlchemy `base.py`/`session.py`, `alembic.ini`, `migrations/env.py`, and `script.py.mako`.
- **Step 3.2 (`0a37f13`):** `Profile` (Google OAuth synced fields: `email`, `display_name`, `avatar_url`, `auth_provider`) and `Workspace` models, Pydantic v2 schemas, owner-scoped repository & service, and initial Alembic migration `0001_phase3_init` (enables `pgvector` extension + creates `profiles` & `workspaces`).
- **Step 3.3 (`3f835e5`):** JWKS/ES256+RS256 Supabase JWT verification (`security.py`, supports Google OAuth & key rotation refresh), FastAPI `main.py`, `/api/v1/health`, `/api/v1/auth/me` (profile upsert), CRUD `/api/v1/workspaces`, and `tests/test_access.py`.
- **Live verification:** `alembic upgrade head` succeeded against Supabase PostgreSQL (Session pooler `aws-1-ap-southeast-1.pooler.supabase.com:5432`); FastAPI Swagger UI (`/docs`) verified at `http://localhost:8000/docs` with 200 status codes.
- **Tests:** `pytest backend/tests/test_document_ir.py backend/tests/test_parsers.py backend/tests/test_access.py -v` → **20/20 passed in `2.89s`**.

## Completed & Unit-Verified — Phase 4: Cloudflare R2 Storage & Uploads (2027-01-01, branch `feat/phase-4-storage-and-uploads`)
- **Models & Migration (`0002_phase4_storage`):** Added `Document` (R2 object key, SHA-256, status, exam-paper grouping & `page_order`), `StorageReservation` (atomic reserve/commit/release), and `ModelUsage` (ready for Phase 5). Verified `upgrade → downgrade → upgrade`.
- **Storage & Quota:** Private Boto3 S3v4 `R2Client` (`providers/storage/r2_client.py`), traversal-safe `storage_service.py`, `utils/hashing.py`, transactional `usage_repository.py` + `usage_service.py` (configurable `25 MiB` max file, `8 GiB` warning, `9 GiB` hard block).
- **Documents API (`api/v1/documents.py`):** `/storage/usage`, `/workspaces/{id}/documents/upload-url`, `/workspaces/{id}/documents`, `/workspaces/{id}/documents/reorder-paper`, `/documents/{id}/confirm`, `/documents/{id}/download-url`, `DELETE /documents/{id}`.
- **Tests:** `pytest backend/tests/test_document_ir.py backend/tests/test_parsers.py backend/tests/test_access.py backend/tests/test_storage.py -v` → **24/24 passed in `3.30s`** (fake in-memory R2 covering isolation, SHA-256 dedup `409`, warning/block `507`, failed confirm releasing bytes, and exam photo reordering).

## Completed & Unit-Verified — Phase 5: AI Provider Integration (2027-01-01, branch `feat/phase-5-ai-providers`)
- **Step 5.1 (`fb5e5e6`):** `schemas/inference.py`, Modal/Groq settings & `resolved_modal_text_url`/`resolved_modal_vision_url` in `config.py`, updated `backend/.env.example` with `MODAL_MULTIMODAL_URL` + optional `GROQ_*`.
- **Step 5.2 (`045b2e2`):** `ModalEmbeddingClient` (`providers/modal/embedding_client.py`) with auto-batching (≤16), 512-dim/finite/L2 validation, retries on `429`/`5xx`, no retry on `401`.
- **Step 5.3 (`c371bdc`):** `ModalTextClient` (vLLM OpenAI-compatible, `303` redirect handling, thinking-mode `max_tokens >= 2048` & empty-content guard, async `generate_batch` semaphore=4) + `ModalVisionClient` (base64 data URI, `max_tokens=1200` default).
- **Step 5.4 (`980e8d6`):** Optional `GroqClient` (`openai/gpt-oss-20b` fast / `openai/gpt-oss-120b` reasoning, single `GROQ_API_KEY`, typed `429` rate-limit error).
- **Step 5.5 (`093c411`):** `AIGateway` (task routing, automatic Groq → Modal fallback on `429`/outage, `model_usage` DB logging) + `scripts/check_models.py` CLI.
- **Step 5.6:** `tests/test_providers.py` offline test suite covering batching, bad dims/NaN/norm, `401`, thinking guard, async batch, vision base64, Groq `429` fallback, and `model_usage` logging.
- **Tests:** `pytest backend/tests/test_document_ir.py backend/tests/test_parsers.py backend/tests/test_access.py backend/tests/test_storage.py backend/tests/test_providers.py -v` → **30/30 passed in `4.31s`**.
- **Phase 4 live verification (recorded):** `alembic upgrade head` succeeded on Supabase (`0001_phase3_init -> 0002_phase4_storage`); live R2 smoke test on `prepnexus-private` passed (`PUT 200`, `HEAD` 26 bytes, `GET 200 match=True`, `DELETE` confirmed gone).

## Completed & Unit-Verified — Phase 6: Document Processing Integration (2027-01-01, branch `feat/phase-6-ingestion-pipeline`)
- **Modal CPU note (`bfb53a2`):** Recorded production requirement to run heavy ingestion (LibreOffice, Tesseract OCR, OpenCV, PyMuPDF) on a **Modal CPU worker** (`2` CPU, `2–4 GiB` RAM, `min_containers=0`) off Render's 512 MB RAM backend.
- **Step 6.1 (`70bbb60`):** `DocumentElement` (`elements`), `ProcessingJob` (`jobs`), `JobAttempt` (`job_attempts`), Alembic migration `0003_phase6_ingestion`, `schemas/job.py`, and ingestion config (`INGESTION_RUN_VISION=false`, `INGESTION_MAX_VISION_FIGURES=15`, `INGESTION_MAX_ATTEMPTS=3`, `INGESTION_STALE_SECONDS=600`).
- **Step 6.2 (`6678127`):** `repositories/job_repository.py` (atomic `SKIP LOCKED` claim, stale job recovery, checkpoint merge, transient-only auto-retry) and `services/job_service.py` (owner isolation, duplicate active job `409`, retry rules).
- **Step 6.3 (`143a962`):** `prompts/vision.md` and `document_intelligence/vision_analysis.py` (size/aspect irrelevance filter, SHA-256 dedup, workspace cache reuse, priority ranking, configurable `15`-figure cap with overflow marked `skipped_cap`).
- **Step 6.4 (`c8c6a39`):** Stateless Modal-CPU-ready `pipelines/ingestion_pipeline.py` (R2 byte helpers, `workspaces/{workspace_id}/documents/{document_id}/assets/{sha256}.png` private R2 uploads, idempotent `elements` upsert, temp dir cleanup, checkpointed resume).
- **Step 6.5 (`53c978f`):** `api/v1/jobs.py` (`/workspaces/{id}/jobs`, `/jobs/{id}`, `/jobs/{id}/retry`, `/documents/{id}/process`), auto-queue after `/documents/{id}/confirm`, and local CLI worker `scripts/worker.py` (`--once` & polling).
- **Step 6.6:** `tests/test_ingestion.py` offline tests (auto-queue, duplicate `409`, isolation `403`, R2 figure extraction without vision, crash/resume zero duplicate elements & zero duplicate vision calls, vision filter/dedup/ranking/`skipped_cap`, permanent vs 3-attempt transient retries).
- **Tests:** `pytest backend/tests/test_document_ir.py backend/tests/test_parsers.py backend/tests/test_access.py backend/tests/test_storage.py backend/tests/test_providers.py backend/tests/test_ingestion.py -v` → **35/35 passed**.

## Completed & Unit-Verified — Phase 7: Retrieval & Indexing (2027-01-01, branch `feat/phase-7-retrieval-and-indexing`)
- **Step 7.1 (`266fc51`):** Installed `pgvector 0.5.1`, added `DocumentChunk` (`chunks` table w/ 512-dim `Vector(512)` on PostgreSQL + JSON variant for SQLite tests, `search_text`, `content_sha256`), and Alembic migration `0004_phase7_chunks` (`HNSW` cosine + `GIN` English FTS indexes).
- **Step 7.2 (`26fffe4`):** Section-aware `retrieval/chunking.py` (`max_words=500`, `overlap_elements=1`, keeps tables/code intact, combines consecutive headings into `heading_path`, skips header/footer noise, attaches figure `asset_keys` & `[Figure Analysis]`).
- **Step 7.3 (`55022a3`):** Workspace-isolated `repositories/vector_repository.py` (idempotent upsert, PostgreSQL `pgvector` cosine + FTS with SQLite offline fallback, neighbor fetch).
- **Step 7.4 (`47c2697`):** `retrieval/indexing.py` (batched `input_type="document"` embeddings with SHA-256 skip-unchanged reuse), `retrieval/hybrid_search.py` (RRF `k=60`, equal weights, exact keyword tie-break, citations), and `retrieval/context_builder.py` (token-budgeted evidence + neighbors + unique R2 figure keys).
- **Step 7.5:** Fixed consecutive heading stacking (`chunking.py`) and keyword tie-break (`hybrid_search.py`), added offline `tests/test_retrieval.py`, verified migration `0004` SQL.
- **Tests:** `pytest backend/tests/test_document_ir.py backend/tests/test_parsers.py backend/tests/test_access.py backend/tests/test_storage.py backend/tests/test_providers.py backend/tests/test_ingestion.py backend/tests/test_retrieval.py -v` → **38/38 passed in `4.25s`**.

## Completed & Unit-Verified — Phase 8: Knowledge & Topic Organization (2027-01-01, branch `feat/phase-8-knowledge-and-topics`)
- **Step 8.1 (`33531bb`):** Added `Topic`, `TopicSource`, and `TopicNormalizationDecision` models, Alembic migration `0005_phase8_topics`, `schemas/topic.py`, `prompts/topics.md`, and config (`COVERAGE_MIN_WORDS=60`, `TOPIC_NORM_USE_LLM=false`).
- **Step 8.2 (`326c988`):** `knowledge/topic_extraction.py` (syllabus units/lists + faculty headings) and `knowledge/topic_normalization.py` (deterministic-first, conflicting qualifier guards, embedding similarity reuse, optional Groq-preferred LLM ONLY for ambiguous pairs, cached decisions, original names preserved as aliases).
- **Step 8.3 (`338eb18`):** `knowledge/topic_mapping.py` (unique faculty elements + chunks + visuals/tables), `knowledge/coverage_analysis.py` (`COVERED` / `THIN` / `VISUAL_ONLY` / `MISSING` heuristic excluding duplicates, headers/footers, and chunk overlap), and `repositories/topic_repository.py`.
- **Step 8.4 (`df8cdb5`):** `pipelines/knowledge_pipeline.py` (optional Phase 7 indexing + pooled existing chunk embeddings + idempotent topic rebuild) and `api/v1/topics.py` (`GET /workspaces/{id}/topics`, `POST /workspaces/{id}/knowledge/build`).
- **Step 8.5:** Fixed `Topic.name` assignment order in `topic_repository.py`, added offline `tests/test_topics.py`, verified migration `0005` SQL.
- **Tests:** `pytest backend/tests/test_document_ir.py backend/tests/test_parsers.py backend/tests/test_access.py backend/tests/test_storage.py backend/tests/test_providers.py backend/tests/test_ingestion.py backend/tests/test_retrieval.py backend/tests/test_topics.py -v` → **42/42 passed in `4.30s`**.

## Completed & Unit-Verified — Phase 9: Past Exam Paper Analysis & Important Questions (2027-01-01, branch `feat/phase-9-exam-analysis`)
- **Step 9.1 (`abffd1c`):** Added `PaperQuestion` and `ImportantQuestion` models, migration `0006_phase9_questions`, `schemas/question.py`, and `prompts/questions.md`.
- **Step 9.2 (`46bd99c`):** `exam_analysis/paper_parser.py` (groups multi-photo uploads by `paper_group_id`, sorts by `page_order`, stitches cross-page continuations, deduplicates identical SHA-256 uploads, parses marks/subparts) and `exam_analysis/question_mapping.py` (topic phrase/alias/token mapping).
- **Step 9.3 (`87ddb25`):** `exam_analysis/priority_scoring.py` (ranks strictly by distinct papers, recency, marks, syllabus/coverage) and `exam_analysis/important_questions.py` (explicitly separates `historical` vs `practice_generated` items; optional Groq-preferred LLM fallback).
- **Step 9.4 (`1a429f1`):** `repositories/question_repository.py`, `pipelines/exam_pipeline.py`, and `api/v1/questions.py` (`GET /workspaces/{id}/questions`, `POST /workspaces/{id}/questions/analyze`).
- **Step 9.5:** Offline `tests/test_questions.py` (cross-page photo stitching as 1 paper, duplicate upload dedup, recency/frequency `high` tier, zero-past-papers mode, workspace isolation) and migration `0006` SQL verification.
- **Tests:** `pytest` across all 9 backend test modules → **44/44 passed in `4.95s`**.

## Completed & Unit-Verified — Phase 10: Study Guide Generation (2027-01-01, branch `feat/phase-10-study-guide-generation`)
- **Step 10.1 (`28c70b8`):** Added `StudyGuide` and `GuideSection` models, migration `0007_phase10_generation`, `schemas/generation.py`, prompts (`concepts.md`, `qa.md`, `visuals.md`), and config (`GENERATION_GROUNDING_MODE=strict`, `GENERATION_MAX_SECTIONS=60`, `GENERATION_MAX_TOKENS_PER_GUIDE=120000`; `supplemented` mode reserved for future external sources).
- **Step 10.2 (`8d90186`):** `generation/content_planner.py` (topic evidence packets, soft cross-section dedup, tables/math/code preserved, SHA-256 `cache_key`) and `generation/visual_planner.py` (reuses unique original R2 figures first, preserves tables, plans Mermaid only when missing & process-oriented).
- **Step 10.3 (`130b628`):** `generation/concept_generator.py` & `generation/qa_generator.py` (STRICT grounding: `MISSING` placeholder, `THIN` limited-coverage notice, `VISUAL_ONLY` diagram focus, `[Past Paper]` vs `[Practice Question]`, `use_llm=True` default for real runs / `False` deterministic dry-run) + `generation/content_validator.py` (citation bounds, visual refs, coverage & duplicate checks).
- **Step 10.4 (`109c673`):** `repositories/generation_repository.py` (section caching by `cache_key`), resumable `pipelines/generation_pipeline.py` (directly callable for tests/Modal CPU, section checkpointing, token budget guard), `services/generation_service.py` (duplicate active job `409`), `api/v1/generation.py` (`POST /workspaces/{id}/guides/generate` → HTTP 202, `GET /workspaces/{id}/guides`, `GET /guides/{id}`), and `worker.py` `generation` dispatch.
- **Step 10.5:** Offline `tests/test_generation.py` + migration `0007` SQL verification.
- **Tests:** `pytest` across all 10 backend test modules → **47/47 passed in `5.07s`**.

## Completed & Unit-Verified — Phase 11: PDF & DOCX Rendering + Exports (2027-01-01, branch `feat/phase-11-rendering-and-exports`)
- **Step 11.1 (`c7b238e`):** Installed `reportlab 4.5.1` (`pip check` clean) and added `rendering/diagrams/mermaid_renderer.py` (syntax validation, content-hash caching, rendering timeouts, priority: `mmdc` → Graphviz → Pillow structured `StructuredDiagramSpec` fallback → text fallback; never assumes Pillow parses arbitrary Mermaid).
- **Step 11.2 (`0f51623`):** Added shared `rendering/document_assembler.py` (Concept guides, Q&A guides, and Important Questions exports; R2 figure fetching, deduped References, parsed headings/tables/math/code/callouts) plus `templates/guide.html` & `templates/print.css` kept for HTML previews & future WeasyPrint.
- **Step 11.3 (`e6b066a`):** Added ReportLab Platypus `rendering/pdf_renderer.py` (cover page, TOC, unit/topic hierarchy, running headers/footers & `Page X of Y`, `repeatRows=1` tables, `KeepTogether` figures+captions, wrapped code & math blocks) and `python-docx` `rendering/docx_renderer.py`.
- **Step 11.4 (`4138712`):** Added `api/v1/exports.py` (`POST /guides/{id}/export`, `GET /guides/{id}/exports/{fmt}/download-url`, `POST /workspaces/{id}/questions/export`) storing files privately in R2 (LLM-free, Modal CPU ready).
- **Step 11.5:** Offline `tests/test_rendering.py` (diagram validation/cache/fallback, PDF/DOCX exports, R2 keys, isolation `403`, and **25–50 page mixed-content stress render**).
- **Tests:** `pytest` across all 11 backend test modules → **50/50 passed in `5.50s`**.

## Completed & Unit-Verified — Phase 12: Cited Follow-up Study Assistant Chatbot (2027-01-02, branch `feat/phase-12-chatbot`)
- **Step 12.1 (`53d0dc5`):** Added optional `GeminiClient` (`providers/gemini/client.py`, OpenAI-compatible `gemini-2.5-flash`), wired **`Groq → Gemini Flash → Modal Qwen3.5-9B`** fallback chain into `AIGateway`, and added `GEMINI_*` + `CHAT_MAX_HISTORY_TURNS=6` to `config.py` and `backend/.env.example`.
- **Step 12.2 (`43a02f4`):** Added `Conversation` & `Message` models (`models/conversation.py`), Alembic migration `0008_phase12_chat`, `schemas/chat.py`, and `prompts/chat.md`.
- **Step 12.3 (`ea21979`):** Added `repositories/conversation_repository.py` (indexed `max_turns=6` fetch), `chatbot/query_rewriting.py` (LLM + deterministic fallback), `chatbot/response_generator.py` (missing-evidence refusal, invalid `[Source N]` stripping, student-facing R2/jargon sanitization, `Slide N` labels for PPTX/PPT), and `chatbot/chat_service.py` (auto-title on first message, full persistent history).
- **Step 12.4 (`5ed9bc9`):** Added owner-isolated `api/v1/chat.py` (`POST/GET /workspaces/{id}/conversations`, `GET/DELETE /conversations/{id}`, `POST /conversations/{id}/messages`) and registered `chat.router` in `api/v1/router.py`.
- **Step 12.5:** Fixed missing `"gemini"` in `schemas/inference.py` `ProviderName` Literal (caught by fallback unit test), added offline `tests/test_chat.py` (Groq→Gemini→Modal fallback, 6-turn history window, query rewriting, missing-evidence refusal, citation stripping/sanitization, `Slide N` labels, cross-user `403`), and verified migration `0008_phase12_chat` offline SQL.
- **Tests:** `pytest backend/tests/ -v` → **57/57 passed in `5.62s`**.

## Remaining / Next
- Run live `alembic upgrade head` against Supabase to apply `0008_phase12_chat` (and `0007_phase10_generation` if not yet applied).
- Optionally add `GEMINI_API_KEY` (Google AI Studio free tier) to `backend/.env` to enable the middle `Gemini Flash` tier in the `Groq → Gemini → Modal` chat fallback chain.
- **TODO (Production Deployment) — Modal CPU Worker:** Configure a Modal CPU function (`2` CPU, `2–4 GiB` RAM, `min_containers=0`, with LibreOffice + Tesseract) to run heavy ingestion, generation, and PDF/DOCX rendering off Render's 512 MB RAM backend. Currently running in **local dev** via `backend/scripts/worker.py`.
- Optional housekeeping: pin exact `MULTIMODAL_MODEL_REVISION` SHA, record final Modal Phase 1B credit delta, rotate previously exposed proxy token if pending, and confirm `MULTIMODAL_SCALEDOWN_WINDOW=360` is live.
- **Next phase:** Phase 13 — React/Vite Frontend (`frontend/src/...` screens wired to FastAPI + Supabase Google OAuth).
