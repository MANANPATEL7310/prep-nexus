"""Validated input/output schemas for AI provider clients and ai_gateway."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

EMBEDDING_DIMENSIONS = 512

ProviderName = Literal["modal", "groq", "gemini", "nvidia"]
EmbeddingInputType = Literal["document", "query"]
ChatRole = Literal["system", "user", "assistant"]


class EmbeddingResult(BaseModel):
    """Validated 512-dim L2-normalized embedding response."""

    model_config = ConfigDict(extra="forbid")

    embeddings: list[list[float]]
    dimensions: int = Field(default=EMBEDDING_DIMENSIONS)
    model: str
    revision: str | None = None
    input_type: EmbeddingInputType = "document"
    count: int = Field(ge=0)
    latency_ms: float = Field(ge=0.0)


class ChatMessage(BaseModel):
    """Single OpenAI-compatible chat turn."""

    model_config = ConfigDict(extra="forbid")

    role: ChatRole
    content: str | list[dict[str, Any]]


class GenerationResult(BaseModel):
    """Normalized response returned by Modal text/vision, Groq, or Gemini clients."""

    model_config = ConfigDict(extra="forbid")

    provider: ProviderName
    model: str
    content: str
    reasoning_content: str | None = None
    finish_reason: str | None = None
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
