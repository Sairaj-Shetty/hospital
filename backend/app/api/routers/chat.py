"""Chat endpoints — conversations with the tool-using agent."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from backend.app.ai.retriever import KnowledgeRetriever
from backend.app.api.deps import (
    client_key,
    get_chat_limiter,
    get_current_user_optional,
    get_retriever,
    settings_dep,
)
from backend.app.config import Settings
from backend.app.db.session import get_db
from backend.app.models import User
from backend.app.schemas.auth import (
    ChatRequest,
    ChatResponse,
    MessageOut,
    SessionCreate,
    SessionRead,
    ToolTraceEntry,
)
from backend.app.services.chat_service import ChatService

router = APIRouter(prefix="/chat", tags=["chat"])


def _service(
    db: Session, settings: Settings, retriever: KnowledgeRetriever
) -> ChatService:
    return ChatService(db, settings, retriever)


@router.post("/sessions", response_model=SessionRead, status_code=201, summary="Start a new conversation")
def create_session(
    payload: SessionCreate,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
    retriever: KnowledgeRetriever = Depends(get_retriever),
    user: Optional[User] = Depends(get_current_user_optional),
) -> SessionRead:
    return SessionRead.model_validate(_service(db, settings, retriever).create_session(user, payload.title))


@router.get("/sessions", response_model=List[SessionRead], summary="My conversations")
def list_sessions(
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
    retriever: KnowledgeRetriever = Depends(get_retriever),
    user: Optional[User] = Depends(get_current_user_optional),
) -> List[SessionRead]:
    service = _service(db, settings, retriever)
    return [SessionRead.model_validate(s) for s in service.list_sessions(user)]


@router.get(
    "/sessions/{session_id}/messages",
    response_model=List[MessageOut],
    summary="Messages of a conversation",
)
def session_messages(
    session_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
    retriever: KnowledgeRetriever = Depends(get_retriever),
    user: Optional[User] = Depends(get_current_user_optional),
) -> List[MessageOut]:
    service = _service(db, settings, retriever)
    return [MessageOut.model_validate(m) for m in service.get_messages(session_id, user)]


@router.post("/messages", response_model=ChatResponse, summary="Send a message to the assistant")
def send_message(
    payload: ChatRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
    settings: Settings = Depends(settings_dep),
    retriever: KnowledgeRetriever = Depends(get_retriever),
) -> ChatResponse:
    get_chat_limiter(settings).check(client_key(request), route="chat:send")
    result = _service(db, settings, retriever).send(
        user, payload.message, payload.session_id
    )
    return ChatResponse(
        session_id=result["session_id"],
        reply=result["reply"],
        tool_trace=[ToolTraceEntry(**t) for t in result["tool_trace"]],
        llm_provider=result["llm_provider"],
    )
