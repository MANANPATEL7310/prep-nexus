"""Resolve conversational follow-ups ('explain the second step', 'give an example of that')."""

from collections.abc import Sequence
import re

from sqlalchemy.orm import Session

from backend.app.core.logging import get_logger
from backend.app.models.conversation import Message
from backend.app.providers.ai_gateway import AIGateway
from backend.app.schemas.inference import ChatMessage

logger = get_logger(__name__)

_FOLLOWUP_RE = re.compile(
    r"\b(it|its|that|this|those|these|they|them|second|first|third|next|previous|"
    r"above|same|step|again|more|elaborate|simpler|example|why|difference)\b",
    re.IGNORECASE,
)


def needs_rewrite(query: str, history: Sequence[Message]) -> bool:
    if not history:
        return False
    words = query.strip().split()
    return len(words) <= 5 or bool(_FOLLOWUP_RE.search(query))


def _deterministic_rewrite(query: str, history: Sequence[Message]) -> str:
    last_user = next((m.content for m in reversed(history) if m.role == "user"), "")
    if not last_user:
        return query.strip()
    return f"{last_user.strip()[:160]} — {query.strip()}"


def rewrite_followup_query(
    query: str,
    history: Sequence[Message],
    *,
    use_llm: bool = True,
    ai_gateway: AIGateway | None = None,
    db: Session | None = None,
    owner_id: str | None = None,
    workspace_id: str | None = None,
) -> str:
    """Turn a context-dependent follow-up into a standalone search query (Groq -> Gemini -> Modal)."""
    cleaned = query.strip()
    if not needs_rewrite(cleaned, history):
        return cleaned

    if use_llm and ai_gateway is not None:
        snippet = "\n".join(
            f"{m.role.title()}: {m.content.strip()[:260]}" for m in history[-4:]
        )
        try:
            res = ai_gateway.generate_text(
                [
                    ChatMessage(
                        role="system",
                        content=(
                            "Rewrite the student's latest follow-up question into ONE standalone "
                            "search query using the conversation history. Output ONLY the rewritten query."
                        ),
                    ),
                    ChatMessage(
                        role="user",
                        content=f"History:\n{snippet}\n\nLatest question: {cleaned}",
                    ),
                ],
                task_type="chat_rewrite",
                prefer_groq=True,
                max_tokens=160,
                temperature=0.0,
                db=db,
                owner_id=owner_id,
                workspace_id=workspace_id,
            )
            rewritten = res.content.strip().strip('"').strip()
            if rewritten and len(rewritten) <= 400:
                return rewritten
        except Exception as exc:
            logger.warning("Query rewrite LLM failed (%s); using deterministic fallback.", type(exc).__name__)

    return _deterministic_rewrite(cleaned, history)
