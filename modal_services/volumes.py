"""Shared Modal Volumes and model configuration.

Only pretrained public model weights, tokenizers, configs, and compiled
inference kernel caches belong in these Volumes. Never store student documents
or credentials here.
"""

import os

import modal

# Shared persistent Volume for pretrained model weights.
MODEL_VOLUME_NAME = os.getenv("PREPNEXUS_MODEL_VOLUME", "prepnexus-model-cache")
MODEL_VOLUME_MOUNT_PATH = "/models"

model_volume = modal.Volume.from_name(MODEL_VOLUME_NAME, create_if_missing=True)

# Persistent cache Volume for vLLM compiled kernels / torch.compile artifacts
# to speed up repeat GPU cold starts.
VLLM_CACHE_VOLUME_NAME = os.getenv("PREPNEXUS_VLLM_CACHE_VOLUME", "prepnexus-vllm-cache")
VLLM_CACHE_MOUNT_PATH = "/root/.cache/vllm"

vllm_cache_volume = modal.Volume.from_name(
    VLLM_CACHE_VOLUME_NAME, create_if_missing=True
)

# ---------------------------------------------------------------------------
# Phase 1A — Embedding model (CPU, 512-dim, verified 2026-12-30)
# ---------------------------------------------------------------------------
EMBEDDING_MODEL_ID = "Qwen/Qwen3-Embedding-0.6B"
EMBEDDING_MODEL_REVISION = os.getenv(
    "EMBEDDING_MODEL_REVISION",
    "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
)
EMBEDDING_DIMENSIONS = 512

EMBEDDING_LOCAL_DIR = (
    f"{MODEL_VOLUME_MOUNT_PATH}/qwen3-embedding-0.6b/{EMBEDDING_MODEL_REVISION}"
)

# ---------------------------------------------------------------------------
# Phase 1B — Unified multimodal model (L4 GPU, FP8-dynamic, text + vision)
# ---------------------------------------------------------------------------
MULTIMODAL_MODEL_ID = os.getenv(
    "MULTIMODAL_MODEL_ID",
    "RedHatAI/Qwen3.5-9B-FP8-dynamic",
)
# Defaults to "main" for the initial download; `download_text.py` prints the
# exact resolved commit SHA so it can be pinned permanently afterward.
MULTIMODAL_MODEL_REVISION = os.getenv("MULTIMODAL_MODEL_REVISION", "main")
MULTIMODAL_SERVED_NAME = os.getenv("MULTIMODAL_SERVED_NAME", "qwen3.5-9b")

MULTIMODAL_LOCAL_DIR = (
    f"{MODEL_VOLUME_MOUNT_PATH}/qwen3.5-9b-fp8-dynamic/{MULTIMODAL_MODEL_REVISION}"
)
