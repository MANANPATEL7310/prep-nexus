"""Authenticated client for the deployed Modal Qwen3-Embedding-0.6B (512-dim) API."""

import math
import time

import httpx

from backend.app.core.config import get_settings
from backend.app.core.exceptions import (
    AppError,
    BadRequestError,
    ServiceUnavailableError,
)
from backend.app.schemas.inference import (
    EMBEDDING_DIMENSIONS,
    EmbeddingInputType,
    EmbeddingResult,
)

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class ProviderResponseError(AppError):
    status_code = 502
    error_code = "provider_bad_response"


def _validate_vectors(
    data: object,
    *,
    expected_count: int,
    expected_dim: int = EMBEDDING_DIMENSIONS,
) -> tuple[list[list[float]], str, str | None]:
    if not isinstance(data, dict):
        raise ProviderResponseError("Embedding response must be a JSON object.")

    dims = data.get("dimensions")
    if dims != expected_dim:
        raise ProviderResponseError(
            f"Expected embedding dimensions={expected_dim}, got {dims!r}."
        )

    rows = data.get("embeddings")
    if not isinstance(rows, list) or len(rows) != expected_count:
        raise ProviderResponseError(
            f"Expected {expected_count} embedding vectors, got "
            f"{len(rows) if isinstance(rows, list) else type(rows).__name__}."
        )

    validated: list[list[float]] = []
    for idx, vec in enumerate(rows):
        if not isinstance(vec, list) or len(vec) != expected_dim:
            raise ProviderResponseError(
                f"Embedding[{idx}] has invalid length (expected {expected_dim})."
            )
        if not all(type(x) in (int, float) and math.isfinite(x) for x in vec):
            raise ProviderResponseError(
                f"Embedding[{idx}] contains non-finite or non-numeric values."
            )
        norm = math.sqrt(sum(float(x) * float(x) for x in vec))
        if not (0.98 <= norm <= 1.02):
            raise ProviderResponseError(
                f"Embedding[{idx}] is not L2-normalized (norm={norm:.4f})."
            )
        validated.append([float(x) for x in vec])

    model = str(data.get("model") or "Qwen/Qwen3-Embedding-0.6B")
    revision = str(data["revision"]) if data.get("revision") else None
    return validated, model, revision


class ModalEmbeddingClient:
    """Calls Modal's CPU embedding API with automatic batching, retries, and validation."""

    def __init__(
        self,
        *,
        endpoint_url: str | None = None,
        modal_key: str | None = None,
        modal_secret: str | None = None,
        max_batch_size: int | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self.endpoint_url = (
            endpoint_url if endpoint_url is not None else settings.modal_embed_url
        ).strip()
        self.modal_key = modal_key if modal_key is not None else settings.modal_key
        self.modal_secret = modal_secret if modal_secret is not None else settings.modal_secret
        self.max_batch_size = max_batch_size or settings.modal_embedding_batch_size
        self.timeout_seconds = timeout_seconds or settings.modal_embed_timeout_seconds
        self.max_retries = settings.modal_max_retries if max_retries is None else max_retries
        self._transport = transport

    def _ensure_configured(self) -> None:
        if not (self.endpoint_url and self.modal_key and self.modal_secret):
            raise ServiceUnavailableError(
                "Modal embedding endpoint or proxy credentials are not configured.",
                error_code="modal_embedding_not_configured",
            )

    def _embed_single_batch(
        self,
        batch: list[str],
        *,
        input_type: EmbeddingInputType,
    ) -> tuple[list[list[float]], str, str | None, float]:
        headers = {
            "Modal-Key": self.modal_key,
            "Modal-Secret": self.modal_secret,
            "Content-Type": "application/json",
        }
        payload = {"texts": batch, "input_type": input_type}
        last_error: Exception | None = None

        with httpx.Client(
            timeout=self.timeout_seconds,
            follow_redirects=True,
            transport=self._transport,
        ) as client:
            for attempt in range(self.max_retries + 1):
                t0 = time.perf_counter()
                try:
                    resp = client.post(self.endpoint_url, headers=headers, json=payload)
                except httpx.RequestError as exc:
                    last_error = exc
                    if attempt < self.max_retries:
                        time.sleep(min(2.0**attempt, 4.0))
                        continue
                    raise ServiceUnavailableError(
                        f"Modal embedding request failed: {type(exc).__name__}.",
                        error_code="modal_embedding_unreachable",
                    ) from exc

                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                    time.sleep(min(2.0**attempt, 4.0))
                    continue

                if resp.status_code in (401, 403):
                    raise ServiceUnavailableError(
                        "Modal embedding authentication failed (check MODAL_KEY/MODAL_SECRET).",
                        error_code="modal_auth_failed",
                    )
                if resp.status_code >= 400:
                    detail = (resp.text or "").strip().replace("\n", " ")[:200]
                    suffix = f" ({detail})" if detail else ""
                    raise ProviderResponseError(
                        f"Modal embedding returned HTTP {resp.status_code}{suffix}."
                    )

                try:
                    data = resp.json()
                except ValueError as exc:
                    raise ProviderResponseError(
                        "Modal embedding returned invalid JSON."
                    ) from exc

                vectors, model, revision = _validate_vectors(
                    data, expected_count=len(batch)
                )
                return vectors, model, revision, elapsed_ms

        raise ServiceUnavailableError(
            f"Modal embedding failed after retries: {last_error}",
            error_code="modal_embedding_failed",
        )

    def embed_texts(
        self,
        texts: list[str],
        *,
        input_type: EmbeddingInputType = "document",
    ) -> EmbeddingResult:
        """Embed an arbitrary list of texts by chunking into safe batches (<= 16)."""
        self._ensure_configured()
        if not texts:
            raise BadRequestError("Cannot embed an empty list of texts.")
        cleaned = [t.strip() for t in texts]
        if any(not t for t in cleaned):
            raise BadRequestError("All embedding input texts must be non-empty.")

        all_vectors: list[list[float]] = []
        total_latency = 0.0
        model_name = "Qwen/Qwen3-Embedding-0.6B"
        revision: str | None = None

        for start in range(0, len(cleaned), self.max_batch_size):
            batch = cleaned[start : start + self.max_batch_size]
            vectors, model_name, revision, batch_ms = self._embed_single_batch(
                batch, input_type=input_type
            )
            all_vectors.extend(vectors)
            total_latency += batch_ms

        return EmbeddingResult(
            embeddings=all_vectors,
            dimensions=EMBEDDING_DIMENSIONS,
            model=model_name,
            revision=revision,
            input_type=input_type,
            count=len(all_vectors),
            latency_ms=round(total_latency, 2),
        )
