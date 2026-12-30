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

## Remaining / Next
- Rotate the temporary proxy token used during initial testing if not yet rotated.
- Optional cleanup: replace deprecated `HF_HUB_ENABLE_HF_TRANSFER` with `HF_XET_HIGH_PERFORMANCE` in `modal_services/images.py` on the next image edit.
- **Next task (Phase 1B):** Configure, download, deploy, and benchmark `Qwen/Qwen3.5-9B` (text mode, vision/diagram mode, and horizontal scaling behavior).
