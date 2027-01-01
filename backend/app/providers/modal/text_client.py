"""Authenticated OpenAI-compatible vLLM client for Modal Qwen3.5-9B (text & batched async)."""

import asyncio
import time
from typing import Any

import httpx

from backend.app.core.config import get_settings
from backend.app.core.exceptions import ServiceUnavailableError
from backend.app.providers.modal.embedding_client import ProviderResponseError
from backend.app.schemas.inference import ChatMessage, GenerationResult

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MIN_THINKING_MAX_TOKENS = 2048


def parse_openai_chat_response(
    data: object,
    *,
    provider: str,
    default_model: str,
    latency_ms: float,
    allow_empty_content: bool = False,
) -> GenerationResult:
    """Validate and normalize an OpenAI-compatible /v1/chat/completions response."""
    if not isinstance(data, dict):
        raise ProviderResponseError("Model response must be a JSON object.")

    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ProviderResponseError("Model response is missing 'choices'.")

    first = choices[0]
    message = first.get("message") if isinstance(first, dict) else None
    if not isinstance(message, dict):
        raise ProviderResponseError("Model response choice is missing 'message'.")

    content = message.get("content")
    reasoning = message.get("reasoning_content") or message.get("reasoning")
    finish_reason = first.get("finish_reason")

    usage = data.get("usage") or {}
    if not isinstance(usage, dict):
        usage = {}
    comp_details = usage.get("completion_tokens_details") or {}
    if not isinstance(comp_details, dict):
        comp_details = {}

    input_tokens = int(usage.get("prompt_tokens") or 0)
    output_tokens = int(usage.get("completion_tokens") or 0)
    reasoning_tokens = int(comp_details.get("reasoning_tokens") or 0)

    text = content.strip() if isinstance(content, str) else ""
    if not text and not allow_empty_content:
        if reasoning_tokens > 0 and finish_reason == "length":
            raise ProviderResponseError(
                f"Thinking mode exhausted max_tokens ({reasoning_tokens} reasoning tokens) "
                "and produced empty content. Increase max_tokens."
            )
        raise ProviderResponseError("Model returned empty content.")

    return GenerationResult(
        provider=provider,  # type: ignore[arg-type]
        model=str(data.get("model") or default_model),
        content=text,
        reasoning_content=str(reasoning).strip() if reasoning else None,
        finish_reason=str(finish_reason) if finish_reason is not None else None,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        reasoning_tokens=reasoning_tokens,
        latency_ms=round(latency_ms, 2),
    )


class ModalTextClient:
    """Calls Modal's vLLM Qwen3.5-9B endpoint with Proxy Auth, 303 handling, and batching."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        model: str | None = None,
        modal_key: str | None = None,
        modal_secret: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        max_concurrency: int | None = None,
        transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (
            base_url if base_url is not None else settings.resolved_modal_text_url
        ).strip().rstrip("/")
        self.model = model or settings.modal_multimodal_model
        self.modal_key = modal_key if modal_key is not None else settings.modal_key
        self.modal_secret = modal_secret if modal_secret is not None else settings.modal_secret
        self.timeout_seconds = timeout_seconds or settings.modal_multimodal_timeout_seconds
        self.max_retries = settings.modal_max_retries if max_retries is None else max_retries
        self.max_concurrency = max_concurrency or settings.modal_multimodal_concurrency
        self._transport = transport
        self._async_transport = async_transport

    def _ensure_configured(self) -> None:
        if not (self.base_url and self.modal_key and self.modal_secret):
            raise ServiceUnavailableError(
                "Modal multimodal endpoint or proxy credentials are not configured.",
                error_code="modal_multimodal_not_configured",
            )

    def _build_headers(self) -> dict[str, str]:
        return {
            "Modal-Key": self.modal_key,
            "Modal-Secret": self.modal_secret,
            "Content-Type": "application/json",
        }

    def _build_payload(
        self,
        messages: list[ChatMessage],
        *,
        max_tokens: int,
        temperature: float,
        enable_thinking: bool,
    ) -> dict[str, Any]:
        effective_max_tokens = (
            max(max_tokens, MIN_THINKING_MAX_TOKENS) if enable_thinking else max_tokens
        )
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [m.model_dump() for m in messages],
            "max_tokens": effective_max_tokens,
            "temperature": temperature,
        }
        if enable_thinking:
            payload["chat_template_kwargs"] = {"enable_thinking": True}
        return payload

    def generate(
        self,
        messages: list[ChatMessage],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        enable_thinking: bool = False,
    ) -> GenerationResult:
        """Send one chat completion request synchronously."""
        self._ensure_configured()
        url = f"{self.base_url}/v1/chat/completions"
        headers = self._build_headers()
        payload = self._build_payload(
            messages,
            max_tokens=max_tokens,
            temperature=temperature,
            enable_thinking=enable_thinking,
        )

        with httpx.Client(
            timeout=self.timeout_seconds,
            follow_redirects=True,
            transport=self._transport,
        ) as client:
            for attempt in range(self.max_retries + 1):
                t0 = time.perf_counter()
                try:
                    resp = client.post(url, headers=headers, json=payload)
                except httpx.RequestError as exc:
                    if attempt < self.max_retries:
                        time.sleep(min(2.0**attempt, 4.0))
                        continue
                    raise ServiceUnavailableError(
                        f"Modal multimodal request failed: {type(exc).__name__}.",
                        error_code="modal_multimodal_unreachable",
                    ) from exc

                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                if resp.status_code in _RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                    time.sleep(min(2.0**attempt, 4.0))
                    continue

                if resp.status_code in (401, 403):
                    raise ServiceUnavailableError(
                        "Modal multimodal authentication failed (check MODAL_KEY/MODAL_SECRET).",
                        error_code="modal_auth_failed",
                    )
                if resp.status_code >= 400:
                    raise ProviderResponseError(
                        f"Modal multimodal returned HTTP {resp.status_code}."
                    )

                try:
                    data = resp.json()
                except ValueError as exc:
                    raise ProviderResponseError(
                        "Modal multimodal returned invalid JSON."
                    ) from exc

                return parse_openai_chat_response(
                    data,
                    provider="modal",
                    default_model=self.model,
                    latency_ms=elapsed_ms,
                )

        raise ServiceUnavailableError("Modal multimodal request failed after retries.")

    async def generate_batch(
        self,
        requests: list[list[ChatMessage]],
        *,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        enable_thinking: bool = False,
    ) -> list[GenerationResult]:
        """Run multiple independent prompts concurrently using a semaphore (default 4).

        Matches vLLM's `@modal.concurrent(max_inputs=4)` continuous batching so
        a single warm GPU processes sections/diagrams in parallel.
        """
        self._ensure_configured()
        semaphore = asyncio.Semaphore(max(1, self.max_concurrency))
        url = f"{self.base_url}/v1/chat/completions"
        headers = self._build_headers()

        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            follow_redirects=True,
            transport=self._async_transport,
        ) as client:

            async def _run_one(msgs: list[ChatMessage]) -> GenerationResult:
                payload = self._build_payload(
                    msgs,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    enable_thinking=enable_thinking,
                )
                async with semaphore:
                    for attempt in range(self.max_retries + 1):
                        t0 = time.perf_counter()
                        try:
                            resp = await client.post(url, headers=headers, json=payload)
                        except httpx.RequestError as exc:
                            if attempt < self.max_retries:
                                await asyncio.sleep(min(2.0**attempt, 4.0))
                                continue
                            raise ServiceUnavailableError(
                                f"Modal async request failed: {type(exc).__name__}.",
                                error_code="modal_multimodal_unreachable",
                            ) from exc

                        elapsed_ms = (time.perf_counter() - t0) * 1000.0
                        if (
                            resp.status_code in _RETRYABLE_STATUS_CODES
                            and attempt < self.max_retries
                        ):
                            await asyncio.sleep(min(2.0**attempt, 4.0))
                            continue
                        if resp.status_code in (401, 403):
                            raise ServiceUnavailableError(
                                "Modal multimodal authentication failed.",
                                error_code="modal_auth_failed",
                            )
                        if resp.status_code >= 400:
                            raise ProviderResponseError(
                                f"Modal multimodal returned HTTP {resp.status_code}."
                            )
                        try:
                            data = resp.json()
                        except ValueError as exc:
                            raise ProviderResponseError(
                                "Modal multimodal returned invalid JSON."
                            ) from exc
                        return parse_openai_chat_response(
                            data,
                            provider="modal",
                            default_model=self.model,
                            latency_ms=elapsed_ms,
                        )
                raise ServiceUnavailableError("Modal async request failed after retries.")

            return list(await asyncio.gather(*(_run_one(msgs) for msgs in requests)))
