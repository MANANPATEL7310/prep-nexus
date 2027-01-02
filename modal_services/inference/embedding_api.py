"""Authenticated CPU embedding API serving Qwen/Qwen3-Embedding-0.6B (512-dim).

Auth: Modal Proxy Auth (`requires_proxy_auth=True`).
Callers must send `Modal-Key` and `Modal-Secret` headers from a Modal Proxy Token.

All runtime limits are configurable via environment variables; defaults match
the agreed Phase 1 testing budget.
"""

import os
import time

import modal

from modal_services.images import embedding_cpu_image
from modal_services.volumes import (
    EMBEDDING_DIMENSIONS,
    EMBEDDING_LOCAL_DIR,
    EMBEDDING_MODEL_ID,
    EMBEDDING_MODEL_REVISION,
    MODEL_VOLUME_MOUNT_PATH,
    model_volume,
)

# Configurable Phase 1 runtime settings.
MAX_CONTAINERS = int(os.getenv("EMBEDDING_MAX_CONTAINERS", "1"))
MIN_CONTAINERS = int(os.getenv("EMBEDDING_MIN_CONTAINERS", "0"))
CPU_CORES = float(os.getenv("EMBEDDING_CPU_CORES", "2.0"))
MEMORY_MIB = int(os.getenv("EMBEDDING_MEMORY_MIB", "4096"))
SCALEDOWN_WINDOW = int(os.getenv("EMBEDDING_SCALEDOWN_WINDOW", "60"))
MAX_BATCH_SIZE = int(os.getenv("EMBEDDING_MAX_BATCH_SIZE", "16"))
MAX_INPUT_CHARS = int(os.getenv("EMBEDDING_MAX_INPUT_CHARS", "32000"))

# Fallback instruction used only if the cached tokenizer/config omits `query` prompt.
DEFAULT_QUERY_INSTRUCTION = (
    "Instruct: Given an academic search query, retrieve relevant study material "
    "passages that answer the query\nQuery: "
)

embedding_app = modal.App("prepnexus-embedding")


@embedding_app.cls(
    image=embedding_cpu_image,
    volumes={MODEL_VOLUME_MOUNT_PATH: model_volume},
    cpu=CPU_CORES,
    memory=MEMORY_MIB,
    min_containers=MIN_CONTAINERS,
    max_containers=MAX_CONTAINERS,
    scaledown_window=SCALEDOWN_WINDOW,
    timeout=240,
)
@modal.concurrent(max_inputs=1)
class EmbeddingService:
    """Loads Qwen3-Embedding-0.6B once per container from the local Volume."""

    @modal.enter()
    def load_model(self) -> None:
        from pathlib import Path

        import torch
        from sentence_transformers import SentenceTransformer

        model_path = Path(EMBEDDING_LOCAL_DIR)
        if not (model_path / "config.json").exists():
            raise RuntimeError(
                f"Model weights not found at {model_path}. "
                "Run `modal run -m modal_services.downloads.download_embedding` first."
            )

        torch.set_num_threads(max(1, int(CPU_CORES)))
        self.model = SentenceTransformer(
            str(model_path),
            device="cpu",
            truncate_dim=EMBEDDING_DIMENSIONS,
            local_files_only=True,
            model_kwargs={"dtype": torch.float32},
        )
        self.has_query_prompt = "query" in getattr(self.model, "prompts", {})
        print(
            f"Loaded {EMBEDDING_MODEL_ID}@{EMBEDDING_MODEL_REVISION} on CPU "
            f"(dim={EMBEDDING_DIMENSIONS}, has_query_prompt={self.has_query_prompt})."
        )

    @modal.fastapi_endpoint(method="POST", requires_proxy_auth=True, docs=False)
    def embed(self, payload: dict) -> dict:
        """Encode a batch of texts into 512-dim L2-normalized vectors."""
        import numpy as np
        from fastapi import HTTPException

        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Request body must be a JSON object.")

        texts = payload.get("texts")
        if not isinstance(texts, list) or len(texts) == 0:
            raise HTTPException(
                status_code=400,
                detail="'texts' must be a non-empty list of strings.",
            )
        if len(texts) > MAX_BATCH_SIZE:
            raise HTTPException(
                status_code=400,
                detail=f"Batch size {len(texts)} exceeds maximum allowed ({MAX_BATCH_SIZE}).",
            )

        cleaned_texts: list[str] = []
        for idx, item in enumerate(texts):
            if not isinstance(item, str) or not item.strip():
                raise HTTPException(
                    status_code=400,
                    detail=f"texts[{idx}] must be a non-empty string.",
                )
            if len(item) > MAX_INPUT_CHARS:
                raise HTTPException(
                    status_code=400,
                    detail=f"texts[{idx}] exceeds max length of {MAX_INPUT_CHARS} characters.",
                )
            cleaned_texts.append(item.strip())

        input_type = payload.get("input_type", "document")
        if input_type not in ("document", "query"):
            raise HTTPException(
                status_code=400,
                detail="'input_type' must be either 'document' or 'query'.",
            )

        start = time.perf_counter()

        if input_type == "query":
            if self.has_query_prompt:
                raw_vectors = self.model.encode(
                    cleaned_texts,
                    batch_size=4,
                    prompt_name="query",
                    normalize_embeddings=True,
                    convert_to_numpy=True,
                    show_progress_bar=False,
                )
            else:
                instructed = [f"{DEFAULT_QUERY_INSTRUCTION}{t}" for t in cleaned_texts]
                raw_vectors = self.model.encode(
                    instructed,
                    batch_size=4,
                    normalize_embeddings=True,
                    convert_to_numpy=True,
                    show_progress_bar=False,
                )
        else:
            raw_vectors = self.model.encode(
                cleaned_texts,
                batch_size=4,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )

        vectors = np.asarray(raw_vectors, dtype=np.float32)
        if vectors.shape != (len(cleaned_texts), EMBEDDING_DIMENSIONS):
            raise HTTPException(
                status_code=500,
                detail=f"Unexpected embedding shape: {list(vectors.shape)}.",
            )
        if not np.all(np.isfinite(vectors)):
            raise HTTPException(
                status_code=500,
                detail="Model produced non-finite embedding values.",
            )

        # Guarantee L2 unit norm after truncation regardless of library version.
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if np.any(norms == 0):
            raise HTTPException(
                status_code=500,
                detail="Model produced a zero-norm embedding vector.",
            )
        vectors = vectors / norms

        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)

        return {
            "embeddings": vectors.tolist(),
            "dimensions": EMBEDDING_DIMENSIONS,
            "model": EMBEDDING_MODEL_ID,
            "revision": EMBEDDING_MODEL_REVISION,
            "input_type": input_type,
            "count": len(cleaned_texts),
            "latency_ms": latency_ms,
        }
