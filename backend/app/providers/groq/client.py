"""Optional Groq OpenAI-compatible client for lightweight chat & classification.

One single GROQ_API_KEY works for all Groq-hosted models (`openai/gpt-oss-20b`,
`openai/gpt-oss-120b`). Cleanly reports unconfigured or rate-limited (HTTP 429)
states so `ai_gateway.py` can fall back to Modal Qwen3.5-9B transparently.
"""

import time

import httpx

from backend.app.core.config import get_settings
from backend.app.core.exceptions import AppError, ServiceUnavailableError
from backend.app.providers.modal.embedding_client import ProviderResponseError
from backend.app.providers.modal.text_client import parse_openai_chat_response
from backend.app.schemas.inference import ChatMessage, GenerationResult


class GroqRateLimitError(AppError):
    status_code = 429
    error_code = "groq_rate_limited"


class GroqClient:
    """Thin authenticated client for Groq's hosted chat completions endpoint."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model_fast: str | None = None,
        model_reasoning: str | None = None,
        timeout_seconds: float | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self.api_key = (api_key if api_key is not None else settings.groq_api_key).strip()
        self.base_url = (base_url or settings.groq_base_url).strip().rstrip("/")
        self.model_fast = model_fast or settings.groq_model_fast
        self.model_reasoning = model_reasoning or settings.groq_model_reasoning
        self.timeout_seconds = timeout_seconds or settings.groq_timeout_seconds
        self._transport = transport

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    def generate(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        use_reasoning_model: bool = False,
        max_tokens: int = 800,
        temperature: float = 0.2,
    ) -> GenerationResult:
        if not self.is_configured:
            raise ServiceUnavailableError(
                "GROQ_API_KEY is not configured.",
                error_code="groq_not_configured",
            )

        selected_model = model or (
            self.model_reasoning if use_reasoning_model else self.model_fast
        )
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": selected_model,
            "messages": [m.model_dump() for m in messages],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

        t0 = time.perf_counter()
        with httpx.Client(timeout=self.timeout_seconds, transport=self._transport) as client:
            try:
                resp = client.post(url, headers=headers, json=payload)
            except httpx.RequestError as exc:
                raise ServiceUnavailableError(
                    f"Groq API request failed: {type(exc).__name__}.",
                    error_code="groq_unreachable",
                ) from exc

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if resp.status_code == 429:
            raise GroqRateLimitError("Groq free-tier rate limit reached.")
        if resp.status_code in (401, 403):
            raise ServiceUnavailableError(
                "Groq authentication failed (check GROQ_API_KEY).",
                error_code="groq_auth_failed",
            )
        if resp.status_code >= 400:
            detail = (resp.text or "").strip().replace("\n", " ")[:200]
            suffix = f" ({detail})" if detail else ""
            raise ProviderResponseError(f"Groq API returned HTTP {resp.status_code}{suffix}.")

        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderResponseError("Groq API returned invalid JSON.") from exc

        return parse_openai_chat_response(
            data,
            provider="groq",
            default_model=selected_model,
            latency_ms=elapsed_ms,
        )
