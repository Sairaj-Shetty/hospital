"""Chat service — persists conversations and drives the agent."""

from __future__ import annotations

import logging
from typing import List, Optional

from sqlalchemy.orm import Session

from backend.app.ai.agent import HospitalAgent, ToolContext
from backend.app.ai.retriever import KnowledgeRetriever
from backend.app.config import Settings
from backend.app.db import session as db_session
from backend.app.exceptions import NotFoundError
from backend.app.models import ConversationSession, Message, User
from backend.app.models.mixins import MessageRole

logger = logging.getLogger(__name__)


class ChatService:
    def __init__(self, db: Session, settings: Settings, retriever: KnowledgeRetriever):
        self.db = db
        self.settings = settings
        self.retriever = retriever

    # ------------------------------------------------------------------ #
    def send(
        self,
        user: Optional[User],
        message: str,
        session_id: Optional[int] = None,
        agent: Optional[HospitalAgent] = None,
    ) -> dict:
        session = self._resolve_session(user, session_id)

        # Persist the user's message first (durability before inference).
        self.db.add(
            Message(
                session_id=session.id,
                role=MessageRole.USER,
                content=message,
                created_at=_now(),
            )
        )
        if session.title in ("New conversation", ""):
            session.title = _title_from(message)
        if user is not None and session.user_id is None:
            session.user_id = user.id  # attach anonymous session after login
        session.updated_at = _now()
        self.db.commit()

        history = [
            {"role": m.role, "content": m.content}
            for m in self._recent_messages(session.id, limit=30)
            if m.role in (MessageRole.USER, MessageRole.ASSISTANT)
        ][:-1]  # exclude the message we just persisted (it is added by the agent)

        ctx = ToolContext(
            session_factory=db_session.SessionLocal,
            settings=self.settings,
            retriever=self.retriever,
            user_id=user.id if user else None,
            user_role=user.role if user else None,
        )
        agent = agent or HospitalAgent(self.settings, _default_registry(), provider=None)
        result = agent.run(message, history, ctx)

        trace = [
            {"name": t.name, "arguments": t.arguments, "ok": t.ok, "summary": t.summary}
            for t in result.tool_trace
        ]
        self.db.add(
            Message(
                session_id=session.id,
                role=MessageRole.ASSISTANT,
                content=result.content,
                tool_metadata={"provider": result.provider_name, "trace": trace} if trace else
                {"provider": result.provider_name},
                created_at=_now(),
            )
        )
        session.updated_at = _now()
        self.db.commit()

        return {
            "session_id": session.id,
            "reply": result.content,
            "tool_trace": trace,
            "llm_provider": result.provider_name,
        }

    # ------------------------------------------------------------------ #
    def create_session(self, user: Optional[User], title: str = "New conversation") -> ConversationSession:
        session = ConversationSession(
            user_id=user.id if user else None, title=title, created_at=_now(), updated_at=_now()
        )
        self.db.add(session)
        self.db.commit()
        self.db.refresh(session)
        return session

    def list_sessions(self, user: Optional[User]) -> List[ConversationSession]:
        if user is None:
            return []
        from backend.app.repositories.conversation_repository import ConversationRepository

        return ConversationRepository(self.db).list_sessions(user.id)

    def get_session(self, session_id: int, user: Optional[User]) -> ConversationSession:
        session = self.db.get(ConversationSession, session_id)
        if session is None:
            raise NotFoundError(f"Conversation {session_id} not found", code="session_not_found")
        if session.user_id is not None and (user is None or session.user_id != user.id):
            raise NotFoundError(f"Conversation {session_id} not found", code="session_not_found")
        return session

    def get_messages(self, session_id: int, user: Optional[User]) -> List[Message]:
        self.get_session(session_id, user)
        from backend.app.repositories.conversation_repository import ConversationRepository

        repo = ConversationRepository(self.db)
        return repo.list_messages(session_id)

    # ------------------------------------------------------------------ #
    def _resolve_session(self, user: Optional[User], session_id: Optional[int]) -> ConversationSession:
        if session_id is None:
            return self.create_session(user)
        return self.get_session(session_id, user)

    def _recent_messages(self, session_id: int, limit: int) -> List[Message]:
        from backend.app.repositories.conversation_repository import ConversationRepository

        repo = ConversationRepository(self.db)
        return repo.list_messages(session_id, limit=limit)


_registry_cache: Optional[object] = None


def _default_registry():
    """Process-level tool registry (stateless, safe to reuse)."""
    global _registry_cache
    if _registry_cache is None:
        from backend.app.ai.tools import ToolRegistry

        _registry_cache = ToolRegistry()
    return _registry_cache


def _now():
    from backend.app.db.session import utcnow

    return utcnow()


def _title_from(message: str) -> str:
    clean = " ".join(message.split())
    return (clean[:60] + "…") if len(clean) > 60 else clean or "New conversation"
