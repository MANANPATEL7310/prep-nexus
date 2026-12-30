"""Deployment entrypoint registering only ready Modal services.

Phase 1: Embedding service ONLY (Qwen/Qwen3-Embedding-0.6B, CPU, 512-dim).
Qwen/Qwen3.5-9B will be registered here only after embedding tests pass.

Deploy from the PrepNexus project root:
    modal deploy -m modal_services.deploy
"""

import modal

from modal_services.inference.embedding_api import embedding_app

app = modal.App("prepnexus-models")
app.include(embedding_app)
