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

## Remaining / Next
- Inspect last 40 log lines to separate cold-start vs actual warm execution time for Vision & Thinking ON
- Record updated Modal credit delta after Phase 1B tests settle
- Pin exact `MULTIMODAL_MODEL_REVISION` SHA (from `RESOLVED_REVISION.txt` / `download_text` summary)
- Rotate the temporary proxy token used during initial testing if not yet rotated
- **Next phase:** Phase 2 — Document Intelligence (local parsers → Document IR JSON)
