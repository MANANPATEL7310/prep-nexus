"""Unified AI gateway routing tasks to Modal (primary) or Groq (lightweight/chat)."""

from sqlalchemy.orm import Session

from backend.app.core.logging import get_logger
from backend.app.models.usage import ModelUsage
from backend.app.providers.gemini.client import GeminiClient, GeminiRateLimitError
from backend.app.providers.groq.client import GroqClient, GroqRateLimitError
from backend.app.providers.modal.embedding_client import (
    ModalEmbeddingClient,
    ProviderResponseError,
)
from backend.app.providers.modal.text_client import ModalTextClient
from backend.app.providers.modal.vision_client import (
    DEFAULT_VISION_MAX_TOKENS,
    ModalVisionClient,
)
from backend.app.core.exceptions import ServiceUnavailableError
from backend.app.schemas.inference import (
    ChatMessage,
    EmbeddingInputType,
    EmbeddingResult,
    GenerationResult,
)

logger = get_logger(__name__)


def _record_usage(
    db: Session | None,
    *,
    owner_id: str | None,
    workspace_id: str | None,
    provider: str,
    model_name: str,
    task_type: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    latency_ms: float | None = None,
    estimated_cost_usd: float = 0.0,
) -> None:
    if db is None or not owner_id:
        return
    entry = ModelUsage(
        owner_id=owner_id,
        workspace_id=workspace_id,
        provider=provider,
        model_name=model_name,
        task_type=task_type,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_ms=latency_ms,
        estimated_cost_usd=estimated_cost_usd,
    )
    db.add(entry)
    db.commit()


class AIGateway:
    """Single backend entrypoint for embeddings, text generation, and vision analysis."""

    def __init__(
        self,
        *,
        embedding_client: ModalEmbeddingClient | None = None,
        text_client: ModalTextClient | None = None,
        vision_client: ModalVisionClient | None = None,
        groq_client: GroqClient | None = None,
        gemini_client: GeminiClient | None = None,
    ) -> None:
        self.embedding = embedding_client or ModalEmbeddingClient()
        self.text = text_client or ModalTextClient()
        self.vision = vision_client or ModalVisionClient(text_client=self.text)
        self.groq = groq_client or GroqClient()
        self.gemini = gemini_client or GeminiClient()

    def embed_texts(
        self,
        texts: list[str],
        *,
        input_type: EmbeddingInputType = "document",
        task_type: str = "embedding",
        db: Session | None = None,
        owner_id: str | None = None,
        workspace_id: str | None = None,
    ) -> EmbeddingResult:
        result = self.embedding.embed_texts(texts, input_type=input_type)
        _record_usage(
            db,
            owner_id=owner_id,
            workspace_id=workspace_id,
            provider="modal",
            model_name=result.model,
            task_type=task_type,
            input_tokens=result.count,
            output_tokens=0,
            latency_ms=result.latency_ms,
        )
        return result

    def generate_text(
        self,
        messages: list[ChatMessage],
        *,
        task_type: str = "generation",
        prefer_groq: bool = False,
        use_groq_reasoning: bool = False,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        enable_thinking: bool = False,
        db: Session | None = None,
        owner_id: str | None = None,
        workspace_id: str | None = None,
    ) -> GenerationResult:
        """Route lightweight requests: Groq -> Gemini Flash -> Modal Qwen3.5-9B."""
        if prefer_groq and not enable_thinking:
            if self.groq.is_configured:
                try:
                    res = self.groq.generate(
                        messages,
                        use_reasoning_model=use_groq_reasoning,
                        max_tokens=max_tokens,
                        temperature=temperature,
                    )
                    _record_usage(
                        db,
                        owner_id=owner_id,
                        workspace_id=workspace_id,
                        provider=res.provider,
                        model_name=res.model,
                        task_type=task_type,
                        input_tokens=res.input_tokens,
                        output_tokens=res.output_tokens,
                        latency_ms=res.latency_ms,
                        estimated_cost_usd=res.estimated_cost_usd,
                    )
                    return res
                except (GroqRateLimitError, ServiceUnavailableError, ProviderResponseError) as exc:
                    logger.warning(
                        "Groq unavailable for task=%s (%s); trying Gemini fallback.",
                        task_type,
                        exc.error_code,
                    )

            if self.gemini.is_configured:
                try:
                    res = self.gemini.generate(
                        messages,
                        max_tokens=max_tokens,
                        temperature=temperature,
                    )
                    _record_usage(
                        db,
                        owner_id=owner_id,
                        workspace_id=workspace_id,
                        provider=res.provider,
                        model_name=res.model,
                        task_type=task_type,
                        input_tokens=res.input_tokens,
                        output_tokens=res.output_tokens,
                        latency_ms=res.latency_ms,
                        estimated_cost_usd=res.estimated_cost_usd,
                    )
                    return res
                except (GeminiRateLimitError, ServiceUnavailableError, ProviderResponseError) as exc:
                    logger.warning(
                        "Gemini unavailable for task=%s (%s); falling back to Modal Qwen3.5-9B.",
                        task_type,
                        exc.error_code,
                    )

        res = self.text.generate(
            messages,
            max_tokens=max_tokens,
            temperature=temperature,
            enable_thinking=enable_thinking,
        )
        _record_usage(
            db,
            owner_id=owner_id,
            workspace_id=workspace_id,
            provider=res.provider,
            model_name=res.model,
            task_type=task_type,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            latency_ms=res.latency_ms,
            estimated_cost_usd=res.estimated_cost_usd,
        )
        return res

    async def generate_text_batch(
        self,
        requests: list[list[ChatMessage]],
        *,
        task_type: str = "batch_generation",
        max_tokens: int = 1024,
        temperature: float = 0.2,
        enable_thinking: bool = False,
        db: Session | None = None,
        owner_id: str | None = None,
        workspace_id: str | None = None,
    ) -> list[GenerationResult]:
        results = await self.text.generate_batch(
            requests,
            max_tokens=max_tokens,
            temperature=temperature,
            enable_thinking=enable_thinking,
        )
        for res in results:
            _record_usage(
                db,
                owner_id=owner_id,
                workspace_id=workspace_id,
                provider=res.provider,
                model_name=res.model,
                task_type=task_type,
                input_tokens=res.input_tokens,
                output_tokens=res.output_tokens,
                latency_ms=res.latency_ms,
                estimated_cost_usd=res.estimated_cost_usd,
            )
        return results

    def analyze_image(
        self,
        image_bytes: bytes,
        *,
        prompt: str,
        mime_type: str = "image/png",
        max_tokens: int = DEFAULT_VISION_MAX_TOKENS,
        task_type: str = "vision_analysis",
        db: Session | None = None,
        owner_id: str | None = None,
        workspace_id: str | None = None,
    ) -> GenerationResult:
        res = self.vision.analyze_image(
            image_bytes,
            prompt=prompt,
            mime_type=mime_type,
            max_tokens=max_tokens,
        )
        _record_usage(
            db,
            owner_id=owner_id,
            workspace_id=workspace_id,
            provider=res.provider,
            model_name=res.model,
            task_type=task_type,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            latency_ms=res.latency_ms,
            estimated_cost_usd=res.estimated_cost_usd,
        )
        return res
