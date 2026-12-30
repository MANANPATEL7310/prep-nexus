"""Shared Modal Volume and embedding model configuration.

Only pretrained public model weights, tokenizers, and configs belong in this
Volume. Never store student documents or credentials here.
"""

import os

import modal

# Shared persistent Volume for pretrained model weights.
MODEL_VOLUME_NAME = os.getenv("PREPNEXUS_MODEL_VOLUME", "prepnexus-model-cache")
MODEL_VOLUME_MOUNT_PATH = "/models"

model_volume = modal.Volume.from_name(MODEL_VOLUME_NAME, create_if_missing=True)

# Pinned embedding model configuration (Phase 1).
# Verify the latest commit SHA on https://huggingface.co/Qwen/Qwen3-Embedding-0.6B
# or override via the EMBEDDING_MODEL_REVISION environment variable.
EMBEDDING_MODEL_ID = "Qwen/Qwen3-Embedding-0.6B"
EMBEDDING_MODEL_REVISION = os.getenv(
    "EMBEDDING_MODEL_REVISION",
    "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
)
EMBEDDING_DIMENSIONS = 512

# Include the revision SHA in the cache path so changing revisions never mixes files.
EMBEDDING_LOCAL_DIR = (
    f"{MODEL_VOLUME_MOUNT_PATH}/qwen3-embedding-0.6b/{EMBEDDING_MODEL_REVISION}"
)
