# Phase 1 — Embedding Milestone (`Qwen/Qwen3-Embedding-0.6B`, 512-dim, CPU)

Only the CPU embedding service is implemented and registered in `deploy.py`.
`Qwen/Qwen3.5-9B` (GPU) is intentionally deferred until this endpoint passes verification.

## Runtime defaults (configurable via env vars)

- Model: `Qwen/Qwen3-Embedding-0.6B` (pinned revision in `volumes.py`)
- Output: 512-dim L2-normalized floats (Matryoshka-truncated from 1024)
- Compute: CPU (`2.0` cores, `4096` MiB RAM, no GPU)
- Scaling: `min_containers=0`, `max_containers=1`, `scaledown_window=60`, `max_inputs=1`
- Batch limit: `16` texts per request
- Auth: Modal Proxy Auth (`Modal-Key` + `Modal-Secret` headers)

## Commands (run from PrepNexus root)

```bash
python3 modal_services/check_embedding.py
modal run -m modal_services.downloads.download_embedding
modal deploy -m modal_services.deploy
```

Do not commit `response.json`, proxy tokens, or any credentials to Git.
