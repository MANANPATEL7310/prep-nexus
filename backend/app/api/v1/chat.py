"""Owner-isolated study-assistant chat thread and cited messaging endpoints."""

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from backend.app.chatbot import chat_service
from backend.app.core.security import get_current_profile
from backend.app.database.session import get_db
from backend.app.models.conversation import Conversation, Message
from backend.app.models.workspace import Profile
from backend.app.schemas.chat import (
    ChatCitationOut,
    ChatMessageOut,
    ConversationDetailOut,
    ConversationOut,
    CreateConversationRequest,
    SendMessageRequest,
    SendMessageResponse,
)

router = APIRouter(tags=["chat"])


def _to_conversation_out(conv: Conversation) -> ConversationOut:
    return ConversationOut(
        id=conv.id,
        workspace_id=conv.workspace_id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


def _to_message_out(msg: Message) -> ChatMessageOut:
    role = "assistant" if msg.role == "assistant" else "user"
    citations = [ChatCitationOut.model_validate(c) for c in (msg.citations_json or [])]
    return ChatMessageOut(
        id=msg.id,
        conversation_id=msg.conversation_id,
        role=role,
        content=msg.content,
        rewritten_query=msg.rewritten_query,
        citations=citations,
        provider=msg.provider,
        model_name=msg.model_name,
        tokens_used=msg.tokens_used,
        created_at=msg.created_at,
    )


@router.post(
    "/workspaces/{workspace_id}/conversations",
    response_model=ConversationOut,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    workspace_id: str,
    payload: CreateConversationRequest | None = None,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> ConversationOut:
    req = payload or CreateConversationRequest()
    conv = chat_service.create_thread(
        db,
        workspace_id=workspace_id,
        owner_id=profile.id,
        title=req.title,
    )
    return _to_conversation_out(conv)


@router.get(
    "/workspaces/{workspace_id}/conversations",
    response_model=list[ConversationOut],
)
def list_conversations(
    workspace_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> list[ConversationOut]:
    threads = chat_service.list_threads(
        db,
        workspace_id=workspace_id,
        owner_id=profile.id,
    )
    return [_to_conversation_out(t) for t in threads]


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailOut,
)
def get_conversation(
    conversation_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> ConversationDetailOut:
    conv, messages = chat_service.get_thread_detail(
        db,
        conversation_id=conversation_id,
        owner_id=profile.id,
    )
    return ConversationDetailOut(
        id=conv.id,
        workspace_id=conv.workspace_id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=[_to_message_out(m) for m in messages],
    )


@router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_conversation(
    conversation_id: str,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> Response:
    chat_service.delete_thread(
        db,
        conversation_id=conversation_id,
        owner_id=profile.id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=SendMessageResponse,
)
def send_chat_message(
    conversation_id: str,
    payload: SendMessageRequest,
    profile: Profile = Depends(get_current_profile),
    db: Session = Depends(get_db),
) -> SendMessageResponse:
    conv, user_msg, assistant_msg = chat_service.send_message(
        db,
        conversation_id=conversation_id,
        owner_id=profile.id,
        content=payload.content,
        top_k=payload.top_k,
        use_llm=payload.use_llm,
    )
    return SendMessageResponse(
        conversation=_to_conversation_out(conv),
        user_message=_to_message_out(user_msg),
        assistant_message=_to_message_out(assistant_msg),
    )
