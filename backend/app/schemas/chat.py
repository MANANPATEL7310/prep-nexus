"""Pydantic schemas for study-assistant threads, messages, and clickable citations."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class CreateConversationRequest(BaseModel):
    title: str | None = Field(default=None, max_length=240)


class SendMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=6, ge=1, le=12)
    use_llm: bool = Field(
        default=True,
        description="True uses Groq -> Gemini -> Modal fallback chain; False runs deterministic dry-run.",
    )


class ChatCitationOut(BaseModel):
    source_number: int
    chunk_id: str
    document_id: str
    filename: str
    citation_label: str
    heading_path: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    asset_keys: list[str] = Field(default_factory=list)


class ChatMessageOut(BaseModel):
    id: str
    conversation_id: str
    role: Literal["user", "assistant"]
    content: str
    rewritten_query: str | None = None
    citations: list[ChatCitationOut] = Field(default_factory=list)
    provider: str | None = None
    model_name: str | None = None
    tokens_used: int = 0
    created_at: datetime


class ConversationOut(BaseModel):
    id: str
    workspace_id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetailOut(ConversationOut):
    messages: list[ChatMessageOut] = Field(default_factory=list)


class SendMessageResponse(BaseModel):
    conversation: ConversationOut
    user_message: ChatMessageOut
    assistant_message: ChatMessageOut
