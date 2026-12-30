"""Deployment entrypoint registering ready Modal services.

Phase 1A: Embedding service (Qwen/Qwen3-Embedding-0.6B, CPU, 512-dim).
Phase 1B: Unified multimodal service (RedHatAI/Qwen3.5-9B-FP8-dynamic, L4 GPU, vLLM).

Deploy from the PrepNexus project root:
    modal deploy -m modal_services.deploy
"""

import modal

from modal_services.inference.embedding_api import embedding_app
from modal_services.inference.text_api import multimodal_app

app = modal.App("prepnexus-models")
app.include(embedding_app)
app.include(multimodal_app)
