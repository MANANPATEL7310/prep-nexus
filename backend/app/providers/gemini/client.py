"""Optional Google Gemini OpenAI-compatible client (fast secondary fallback after Groq)."""

from backend.app.core.config import get_settings
from backend.app.core.exceptions import AppError, ServiceUnavailableError
from backend.app.providers.modal.embedding_client import ProviderResponseError
from backend.app.providers.modal.text_client import parse_openai_chat_response
from backend.app.schemas.inference import ChatMessage, GenerationResult
import httpx
import time


class GeminiRateLimitError(AppError):
    status_code = 429
    error_code = "gemini_rate_limited"


class GeminiClient:
    """Thin authenticated client for Gemini's OpenAI-compatible chat completions API."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self.api_key = (api_key if api_key is not None else settings.gemini_api_key).strip()
        self.base_url = (base_url or settings.gemini_base_url).strip().rstrip("/")
        self.model = model or settings.gemini_model
        self.timeout_seconds = timeout_seconds or settings.gemini_timeout_seconds
        self._transport = transport

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    def generate(
        self,
        messages: list[ChatMessage],
        *,
        model: str | None = None,
        max_tokens: int = 800,
        temperature: float = 0.2,
    ) -> GenerationResult:
        if not self.is_configured:
            raise ServiceUnavailableError(
                "GEMINI_API_KEY is not configured.",
                error_code="gemini_not_configured",
            )

        selected_model = model or self.model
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
                    f"Gemini API request failed: {type(exc).__name__}.",
                    error_code="gemini_unreachable",
                ) from exc

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if resp.status_code == 429:
            raise GeminiRateLimitError("Gemini free-tier rate limit reached.")
        if resp.status_code in (401, 403):
            raise ServiceUnavailableError(
                "Gemini authentication failed (check GEMINI_API_KEY).",
                error_code="gemini_auth_failed",
            )
        if resp.status_code >= 400:
            detail = (resp.text or "").strip().replace("\n", " ")[:200]
            suffix = f" ({detail})" if detail else ""
            raise ProviderResponseError(f"Gemini API returned HTTP {resp.status_code}{suffix}.")

        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderResponseError("Gemini API returned invalid JSON.") from exc

        return parse_openai_chat_response(
            data,
            provider="gemini",
            default_model=selected_model,
            latency_ms=elapsed_ms,
        )
