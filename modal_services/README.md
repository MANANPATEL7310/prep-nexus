# Phase 1 — Modal Models (`Qwen3-Embedding-0.6B` + `Qwen3.5-9B-FP8-dynamic`)

Two independent Modal inference services composed under `prepnexus-models`:

1. **Embedding (Phase 1A — Verified 2026-12-30):** `Qwen/Qwen3-Embedding-0.6B`, CPU (`2.0` cores, `4096` MiB), **512-dim** L2-normalized vectors, `min=0`, `max=1`, `scaledown=60s`, `max_inputs=1`, `MAX_BATCH_SIZE=16`.
2. **Unified Multimodal (Phase 1B):** `RedHatAI/Qwen3.5-9B-FP8-dynamic` (~14 GB), **L4 GPU (24 GB)** with fallback to **L40S (48 GB)**, vLLM OpenAI-compatible server (`/v1/chat/completions`), `max_model_len=16384`, `min=0`, `max=1`, `scaledown=360s` (6 min), thinking OFF by default (opt-in via `"chat_template_kwargs": {"enable_thinking": true}`), video disabled (`image=4, video=0`).

Both endpoints enforce **Modal Proxy Auth** (`Modal-Key` + `Modal-Secret` headers). Scoped proxy tokens must be allowed on the `main` environment:

```bash
modal workspace proxy-tokens allow <TOKEN_ID> main
```

## Commands (run from PrepNexus root)

```bash
python3 modal_services/check_embedding.py
modal run -m modal_services.downloads.download_embedding
modal run -m modal_services.downloads.download_text
modal deploy -m modal_services.deploy
```

Do not commit `.env`, `response.json`, proxy tokens, or any credentials to Git.
