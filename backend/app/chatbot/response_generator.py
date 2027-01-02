"""Grounded, cited chat answer generator using Groq -> Gemini -> Modal Qwen3.5-9B."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any

from sqlalchemy.orm import Session

from backend.app.generation.concept_generator import sanitize_student_markdown
from backend.app.models.conversation import Message
from backend.app.providers.ai_gateway import AIGateway
from backend.app.retrieval.context_builder import EvidenceContext
from backend.app.schemas.inference import ChatMessage

_PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "chat.md"
_SOURCE_TAG_RE = re.compile(r"\[Source\s+(\d+)\]")

MISSING_EVIDENCE_REPLY = (
    "I couldn't find enough information about that in your uploaded materials for this subject. "
    "Try uploading the relevant lecture notes or rephrasing your question."
)


@dataclass(frozen=True)
class ChatAnswerResult:
    content: str
    citations: list[dict[str, Any]] = field(default_factory=list)
    provider: str = "deterministic"
    model_name: str = "grounded-fallback"
    tokens_used: int = 0


def _format_citations(context: EvidenceContext) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for c in context.citations:
        is_slides = c.filename.lower().endswith((".pptx", ".ppt"))
        label = c.citation_label
        if is_slides:
            label = label.replace(" · p.", " · Slide ")
        out.append(
            {
                "source_number": c.source_number,
                "chunk_id": c.chunk_id,
                "document_id": c.document_id,
                "filename": c.filename,
                "citation_label": label,
                "heading_path": c.heading_path,
                "page_start": c.page_start,
                "page_end": c.page_end,
                "asset_keys": list(c.asset_keys),
            }
        )
    return out


def _strip_invalid_citations(text: str, max_source_num: int) -> str:
    def _repl(match: re.Match[str]) -> str:
        num = int(match.group(1))
        return match.group(0) if 1 <= num <= max_source_num else ""

    cleaned = _SOURCE_TAG_RE.sub(_repl, text)
    return re.sub(r" {2,}", " ", cleaned).strip()


def generate_chat_answer(
    question: str,
    *,
    context: EvidenceContext,
    history: Sequence[Message],
    use_llm: bool = True,
    ai_gateway: AIGateway | None = None,
    db: Session | None = None,
    owner_id: str | None = None,
    workspace_id: str | None = None,
) -> ChatAnswerResult:
    """Generate a strictly grounded, sanitized answer citing only real workspace sources."""
    if not context.citations or not context.formatted_text.strip():
        return ChatAnswerResult(
            content=MISSING_EVIDENCE_REPLY,
            citations=[],
            provider="guardrail",
            model_name="missing-evidence",
            tokens_used=0,
        )

    formatted_citations = _format_citations(context)
    max_num = len(formatted_citations)

    if not use_llm or ai_gateway is None:
        bullets = [
            f"- {cit['citation_label']}: grounded excerpt available [Source {cit['source_number']}]."
            for cit in formatted_citations[:3]
        ]
        summary = (
            "Based on your uploaded materials:\n\n"
            + "\n".join(bullets)
            + f"\n\nRelevant context excerpt:\n{context.formatted_text[:600]}"
        )
        return ChatAnswerResult(
            content=sanitize_student_markdown(summary),
            citations=formatted_citations,
            provider="deterministic",
            model_name="dry-run",
            tokens_used=0,
        )

    system_prompt = _PROMPT_PATH.read_text(encoding="utf-8").strip()
    messages: list[ChatMessage] = [ChatMessage(role="system", content=system_prompt)]

    for m in history:
        role = "assistant" if m.role == "assistant" else "user"
        messages.append(ChatMessage(role=role, content=m.content[:1200]))

    messages.append(
        ChatMessage(
            role="user",
            content=(
                f"Course material excerpts:\n{context.formatted_text}\n\n"
                f"Student question: {question.strip()}"
            ),
        )
    )

    res = ai_gateway.generate_text(
        messages,
        task_type="chat_answer",
        prefer_groq=True,  # Groq -> Gemini Flash -> Modal Qwen3.5-9B
        max_tokens=700,
        temperature=0.2,
        db=db,
        owner_id=owner_id,
        workspace_id=workspace_id,
    )
    sanitized = sanitize_student_markdown(res.content)
    cleaned = _strip_invalid_citations(sanitized, max_num)

    return ChatAnswerResult(
        content=cleaned,
        citations=formatted_citations,
        provider=res.provider,
        model_name=res.model,
        tokens_used=res.input_tokens + res.output_tokens,
    )
