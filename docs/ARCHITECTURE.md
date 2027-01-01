# Architecture

React on Vercel calls FastAPI on Render. Python pipelines manage job state in Supabase PostgreSQL. A worker must be running to claim background jobs. R2 holds private objects. pgvector holds searchable **512-dimensional** embeddings (`Qwen/Qwen3-Embedding-0.6B`).

Modal hosts **two** inference services independently:
1. **Embedding Service (CPU):** `Qwen/Qwen3-Embedding-0.6B` (Matryoshka 512-dim, L2-normalized).
2. **Unified Multimodal Service (L4 GPU, FP8/INT8):** `Qwen/Qwen3.5-9B` serving both text generation and vision/diagram analysis.

Under heavy workload, `Qwen/Qwen3.5-9B` scales **horizontally** via multiple Modal container replicas with continuous batching (vLLM/SGLang), backed by job queuing (and optional separate queue/deployment isolation of the *same* `Qwen3.5-9B` model if batch ingestion competes with interactive requests). We do **not** fall back to separate older models (`Qwen3-8B` / `Qwen3-VL-4B-Instruct`). Lightweight interactive tasks can offload to Groq when configured.

Only backend clients call Modal endpoints through `ai_gateway.py`. No central agent is needed.

## Deferred Infrastructure Note — Modal CPU Worker (Production)

Because Render has only **512 MB RAM**, heavy document ingestion work (**LibreOffice `.ppt`/slide rendering, Tesseract OCR, OpenCV deskewing, and large PDF parsing**) must **not** run inside the Render FastAPI web process.

- **Local development (current — Phase 6):** Run jobs locally via `.venv/bin/python -m backend.scripts.worker` (with `--once` option) using the local Mac environment.
- **Production deployment (TODO later):** Configure a dedicated **Modal CPU worker** (same Modal account/credits, `2` CPU cores, `2–4 GiB` RAM, `min_containers=0`, image containing `libreoffice` + `tesseract-ocr` + backend deps) that invokes the **exact same** stateless `backend/app/pipelines/ingestion_pipeline.py` function (`run_ingestion_job(...)`). No code rewrite required; Render remains strictly lightweight (auth, uploads, DB job queuing, status polling).
