"""Coordinator tying thread history (PostgreSQL), query rewriting, hybrid search, and cited answers."""

from sqlalchemy.orm import Session

from backend.app.chatbot.query_rewriting import rewrite_followup_query
from backend.app.chatbot.response_generator import generate_chat_answer
from backend.app.core.config import get_settings
from backend.app.core.exceptions import ForbiddenError, NotFoundError
from backend.app.models.conversation import Conversation, Message
from backend.app.providers.ai_gateway import AIGateway
from backend.app.repositories import conversation_repository as conv_repo
from backend.app.retrieval.context_builder import build_context
from backend.app.retrieval.hybrid_search import hybrid_search
from backend.app.services import workspace_service


def get_owned_conversation(
    db: Session,
    *,
    conversation_id: str,
    owner_id: str,
) -> Conversation:
    conv = conv_repo.get_conversation_by_id(db, conversation_id)
    if conv is None:
        raise NotFoundError(f"Conversation '{conversation_id}' not found.")
    if conv.owner_id != owner_id:
        raise ForbiddenError("You do not have access to this conversation.")
    return conv


def create_thread(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
    title: str | None = None,
) -> Conversation:
    workspace_service.get_owned_workspace(db, workspace_id=workspace_id, owner_id=owner_id)
    conv = conv_repo.create_conversation(
        db,
        workspace_id=workspace_id,
        owner_id=owner_id,
        title=(title.strip() if title and title.strip() else "New Study Chat"),
    )
    db.commit()
    db.refresh(conv)
    return conv


def list_threads(
    db: Session,
    *,
    workspace_id: str,
    owner_id: str,
) -> list[Conversation]:
    workspace_service.get_owned_workspace(db, workspace_id=workspace_id, owner_id=owner_id)
    return conv_repo.list_workspace_conversations(
        db, workspace_id=workspace_id, owner_id=owner_id
    )


def get_thread_detail(
    db: Session,
    *,
    conversation_id: str,
    owner_id: str,
) -> tuple[Conversation, list[Message]]:
    conv = get_owned_conversation(db, conversation_id=conversation_id, owner_id=owner_id)
    messages = conv_repo.list_messages(db, conversation_id=conv.id)
    return conv, messages


def delete_thread(
    db: Session,
    *,
    conversation_id: str,
    owner_id: str,
) -> None:
    conv = get_owned_conversation(db, conversation_id=conversation_id, owner_id=owner_id)
    conv_repo.delete_conversation(db, conv)
    db.commit()


def send_message(
    db: Session,
    *,
    conversation_id: str,
    owner_id: str,
    content: str,
    top_k: int = 6,
    use_llm: bool = True,
    ai_gateway: AIGateway | None = None,
) -> tuple[Conversation, Message, Message]:
    """Persist user question, retrieve workspace evidence using last 6 turns, and reply with citations."""
    settings = get_settings()
    conv = get_owned_conversation(db, conversation_id=conversation_id, owner_id=owner_id)

    # Fetch last N turns BEFORE inserting current user message (~5-30ms indexed query)
    history = conv_repo.list_recent_messages(
        db,
        conversation_id=conv.id,
        max_turns=settings.chat_max_history_turns,
    )
    is_first_message = len(history) == 0 and conv.title == "New Study Chat"

    gateway = ai_gateway or AIGateway()
    rewritten = rewrite_followup_query(
        content,
        history,
        use_llm=use_llm,
        ai_gateway=gateway,
        db=db,
        owner_id=owner_id,
        workspace_id=conv.workspace_id,
    )

    hits = hybrid_search(
        db,
        workspace_id=conv.workspace_id,
        query=rewritten,
        ai_gateway=gateway,
        owner_id=owner_id,
        top_k=top_k,
    )
    context = build_context(
        db,
        workspace_id=conv.workspace_id,
        hits=hits,
        max_words=1800,
        neighbor_radius=0,
    )

    answer = generate_chat_answer(
        content,
        context=context,
        history=history,
        use_llm=use_llm,
        ai_gateway=gateway,
        db=db,
        owner_id=owner_id,
        workspace_id=conv.workspace_id,
    )

    user_msg = conv_repo.add_message(
        db,
        conversation_id=conv.id,
        workspace_id=conv.workspace_id,
        owner_id=owner_id,
        role="user",
        content=content.strip(),
        rewritten_query=rewritten if rewritten != content.strip() else None,
    )
    assistant_msg = conv_repo.add_message(
        db,
        conversation_id=conv.id,
        workspace_id=conv.workspace_id,
        owner_id=owner_id,
        role="assistant",
        content=answer.content,
        rewritten_query=rewritten if rewritten != content.strip() else None,
        citations=answer.citations,
        provider=answer.provider,
        model_name=answer.model_name,
        tokens_used=answer.tokens_used,
    )
    new_title = content.strip()[:72] if is_first_message else None
    conv_repo.touch_conversation(db, conv, new_title=new_title)
    db.commit()
    db.refresh(conv)
    db.refresh(user_msg)
    db.refresh(assistant_msg)
    return conv, user_msg, assistant_msg
