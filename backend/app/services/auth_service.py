"""Authentication / registration service."""

from __future__ import annotations

from typing import Optional, Tuple

from sqlalchemy.orm import Session

from backend.app.config import Settings
from backend.app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from backend.app.db.session import utcnow
from backend.app.exceptions import AuthenticationError, ConflictError
from backend.app.models import User
from backend.app.models.mixins import UserRole
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.auth import UserCreate


class AuthService:
    def __init__(self, db: Session, settings: Settings):
        self.db = db
        self.settings = settings
        self.users = UserRepository(db)

    # ------------------------------------------------------------------ #
    def register(self, payload: UserCreate) -> Tuple[User, str]:
        """Create a patient account and return (user, jwt)."""
        existing = self.users.get_by_email(payload.email)
        if existing is not None:
            raise ConflictError("An account with this email already exists", code="email_taken")

        user = User(
            email=payload.email.lower().strip(),
            full_name=payload.full_name.strip(),
            phone=payload.phone.strip() if payload.phone else None,
            password_hash=hash_password(payload.password),
            role=UserRole.PATIENT,
            is_active=True,
            is_synthetic_test_data=True,
        )
        self.users.create(user)
        self.db.commit()
        self.db.refresh(user)
        return user, self._issue_token(user)

    def login(self, email: str, password: str) -> Tuple[User, str]:
        user = self.users.get_by_email(email)
        if user is None or not user.is_active or not verify_password(password, user.password_hash):
            raise AuthenticationError("Invalid email or password", code="invalid_credentials")
        user.last_login_at = utcnow()
        self.db.commit()
        self.db.refresh(user)
        return user, self._issue_token(user)

    def get_current_user(self, token: str) -> User:
        try:
            payload = decode_access_token(self.settings, token)
        except Exception:
            raise AuthenticationError("Invalid or expired access token", code="invalid_token")
        try:
            user_id = int(payload["sub"])
        except (KeyError, ValueError):
            raise AuthenticationError("Invalid token payload", code="invalid_token")
        user = self.users.get_by_id(user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("User no longer exists or is inactive", code="invalid_token")
        return user

    # ------------------------------------------------------------------ #
    def _issue_token(self, user: User) -> str:
        return create_access_token(
            self.settings,
            subject=str(user.id),
            extra_claims={"role": user.role, "email": user.email},
        )

    # ------------------------------------------------------------------ #
    def ensure_admin(
        self, email: str, password: str, full_name: str = "Hospital Admin"
    ) -> Optional[User]:
        """Create the admin account if it does not exist yet (seeding helper)."""
        if self.users.get_by_email(email) is not None:
            return None
        admin = User(
            email=email.lower().strip(),
            full_name=full_name,
            password_hash=hash_password(password),
            role=UserRole.ADMIN,
            is_active=True,
            is_synthetic_test_data=True,
        )
        self.users.create(admin)
        self.db.flush()
        return admin
