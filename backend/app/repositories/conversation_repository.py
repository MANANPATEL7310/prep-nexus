"""Owner/workspace-isolated persistence for ChatGPT-style conversations and messages."""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.conversation import Conversation, Message


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def create_conversation(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
    title: str = "New Study Chat",
) -> Conversation:
    conv = Conversation(
        workspace_id=workspace_id,
        owner_id=owner_id,
        title=title[:240],
    )
    db.add(conv)
    db.flush()
    return conv


def get_conversation_by_id(db: Session, conversation_id: str) -> Conversation | None:
    return db.execute(
        select(Conversation).where(Conversation.id == conversation_id)
    ).scalar_one_or_none()


def list_workspace_conversations(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
) -> list[Conversation]:
    return list(
        db.execute(
            select(Conversation)
            .where(
                Conversation.workspace_id == workspace_id,
                Conversation.owner_id == owner_id,
            )
            .order_by(Conversation.updated_at.desc())
        )
        .scalars()
        .all()
    )


def list_messages(db: Session, *, conversation_id: str) -> list[Message]:
    return list(
        db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
        )
        .scalars()
        .all()
    )


def list_recent_messages(
    db: Session,
    *,
    conversation_id: str,
    max_turns: int = 6,
) -> list[Message]:
    """Fetch only the last `max_turns` user/assistant pairs (~5-30ms indexed query)."""
    limit = max(2, max_turns * 2)
    rows = list(
        db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    rows.reverse()
    return rows


def add_message(
    db: Session,
    *,
    conversation_id: str,
    workspace_id: str,
    owner_id: str,
    role: str,
    content: str,
    rewritten_query: str | None = None,
    citations: list[dict[str, Any]] | None = None,
    provider: str | None = None,
    model_name: str | None = None,
    tokens_used: int = 0,
) -> Message:
    msg = Message(
        conversation_id=conversation_id,
        workspace_id=workspace_id,
        owner_id=owner_id,
        role=role,
        content=content,
        rewritten_query=rewritten_query,
        citations_json=list(citations or []),
        provider=provider,
        model_name=model_name,
        tokens_used=tokens_used,
    )
    db.add(msg)
    db.flush()
    return msg


def touch_conversation(
    db: Session,
    conv: Conversation,
    *,
    new_title: str | None = None,
) -> None:
    if new_title:
        conv.title = new_title[:240]
    conv.updated_at = _utcnow()
    db.flush()


def delete_conversation(db: Session, conv: Conversation) -> None:
    db.delete(conv)
    db.flush()
