# Progress

Scaffold prepared. Architecture finalized to **two Modal models**:
- Embeddings: `Qwen/Qwen3-Embedding-0.6B` (CPU, **512-dim** Matryoshka, L2-normalized)
- Text + Vision: single `Qwen/Qwen3.5-9B` (L4 GPU, FP8/INT8, horizontal scaling via Modal replicas under heavy load)

No live models tested or services deployed yet. Next task is deploying and verifying one `Qwen/Qwen3-Embedding-0.6B` 512-dim embedding request (update `modal_services/check_embedding.py` and `modal_services/README.md` before running). Record the tested revision, date, latency, cost and outcome here.
