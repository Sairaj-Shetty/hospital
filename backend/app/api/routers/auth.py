"""Authentication endpoints: register / login / me."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from backend.app.api.deps import (
    client_key,
    get_auth_limiter,
    get_current_user,
    settings_dep,
)
from backend.app.config import Settings
from backend.app.db.session import get_db
from backend.app.models import User
from backend.app.schemas.auth import LoginRequest, TokenResponse, UserCreate, UserRead
from backend.app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=201, summary="Create a patient account")
def register(
    payload: UserCreate,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> TokenResponse:
    get_auth_limiter(settings).check(client_key(request), route="auth:register")
    user, token = AuthService(db, settings).register(payload)
    return TokenResponse(
        access_token=token,
        expires_in=settings.access_token_expire_minutes * 60,
        user=UserRead.model_validate(user),
    )


@router.post("/login", response_model=TokenResponse, summary="Exchange credentials for a JWT")
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> TokenResponse:
    get_auth_limiter(settings).check(client_key(request), route="auth:login")
    user, token = AuthService(db, settings).login(payload.email, payload.password)
    return TokenResponse(
        access_token=token,
        expires_in=settings.access_token_expire_minutes * 60,
        user=UserRead.model_validate(user),
    )


@router.get("/me", response_model=UserRead, summary="Current authenticated user")
def me(user: User = Depends(get_current_user)) -> UserRead:
    return UserRead.model_validate(user)
