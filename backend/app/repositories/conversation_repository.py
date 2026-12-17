"""Repository layer — conversation sessions, messages, knowledge documents."""

from __future__ import annotations

from typing import List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models import ConversationSession, KnowledgeDocument, Message


class ConversationRepository:
    def __init__(self, db: Session):
        self.db = db

    # --- sessions ------------------------------------------------------ #
    def create_session(self, session: ConversationSession) -> ConversationSession:
        self.db.add(session)
        self.db.flush()
        return session

    def get_session(self, session_id: int) -> Optional[ConversationSession]:
        return self.db.get(ConversationSession, session_id)

    def list_sessions(self, user_id: int) -> List[ConversationSession]:
        stmt = (
            select(ConversationSession)
            .where(ConversationSession.user_id == user_id)
            .order_by(ConversationSession.updated_at.desc())
        )
        return list(self.db.execute(stmt).scalars())

    def touch_session(self, session: ConversationSession) -> None:
        from backend.app.db.session import utcnow

        session.updated_at = utcnow()
        self.db.flush()

    # --- messages ------------------------------------------------------ #
    def add_message(self, message: Message) -> Message:
        self.db.add(message)
        self.db.flush()
        return message

    def list_messages(
        self, session_id: int, limit: Optional[int] = None, roles: Optional[List[str]] = None
    ) -> List[Message]:
        stmt = select(Message).where(Message.session_id == session_id)
        if roles:
            stmt = stmt.where(Message.role.in_(roles))
        stmt = stmt.order_by(Message.created_at.asc(), Message.id.asc())
        if limit:
            # take the most recent `limit` messages, then restore chronological order
            sub = (
                select(Message.id)
                .where(Message.session_id == session_id)
                .order_by(Message.created_at.desc(), Message.id.desc())
                .limit(limit)
            )
            ids = [row[0] for row in self.db.execute(sub).all()]
            if not ids:
                return []
            stmt = select(Message).where(Message.id.in_(ids)).order_by(
                Message.created_at.asc(), Message.id.asc()
            )
        return list(self.db.execute(stmt).scalars())

    def message_count(self, session_id: int) -> int:
        stmt = select(func.count(Message.id)).where(Message.session_id == session_id)
        return int(self.db.execute(stmt).scalar_one())


class KnowledgeRepository:
    def __init__(self, db: Session):
        self.db = db

    def list(self, active_only: bool = True) -> List[KnowledgeDocument]:
        stmt = select(KnowledgeDocument).order_by(KnowledgeDocument.category, KnowledgeDocument.title)
        if active_only:
            stmt = stmt.where(KnowledgeDocument.is_active.is_(True))
        return list(self.db.execute(stmt).scalars())

    def get(self, doc_id: int) -> Optional[KnowledgeDocument]:
        return self.db.get(KnowledgeDocument, doc_id)

    def get_by_slug(self, slug: str) -> Optional[KnowledgeDocument]:
        stmt = select(KnowledgeDocument).where(KnowledgeDocument.slug == slug)
        return self.db.execute(stmt).scalar_one_or_none()

    def count_active(self) -> int:
        stmt = select(func.count(KnowledgeDocument.id)).where(
            KnowledgeDocument.is_active.is_(True)
        )
        return int(self.db.execute(stmt).scalar_one())

    def create(self, doc: KnowledgeDocument) -> KnowledgeDocument:
        self.db.add(doc)
        self.db.flush()
        return doc

    def keyword_search(self, query: str, limit: int = 5) -> List[KnowledgeDocument]:
        """SQL LIKE fallback used when the vector store returns nothing."""
        like = f"%{query.strip()}%"
        stmt = (
            select(KnowledgeDocument)
            .where(
                KnowledgeDocument.is_active.is_(True),
                (KnowledgeDocument.title.ilike(like))
                | (KnowledgeDocument.content.ilike(like))
                | (KnowledgeDocument.category.ilike(like)),
            )
            .limit(limit)
        )
        return list(self.db.execute(stmt).scalars())
