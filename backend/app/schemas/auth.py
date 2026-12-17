"""Pydantic request/response schemas — users & auth."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

_PASSWORD_RE = re.compile(r"^(?=.*[A-Za-z])(?=.*\d).{8,}$")


class UserBase(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=30)


class UserCreate(UserBase):
    password: str = Field(min_length=8, max_length=128)

    @field_validator("password")
    @classmethod
    def _strong_enough(cls, v: str) -> str:
        if not _PASSWORD_RE.match(v):
            raise ValueError(
                "Password must be at least 8 characters and contain both letters and digits"
            )
        return v

    @field_validator("full_name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        v = v.strip()
        if not re.fullmatch(r"[A-Za-z .'\-]{2,120}", v):
            raise ValueError("full_name may only contain letters, spaces, dots, hyphens")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str
    phone: Optional[str] = None
    role: str
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserRead


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    tool_metadata: Optional[dict] = None
    created_at: datetime


class SessionCreate(BaseModel):
    title: str = Field(default="New conversation", max_length=200)


class SessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    created_at: datetime
    updated_at: datetime


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: Optional[int] = None


class ToolTraceEntry(BaseModel):
    name: str
    arguments: dict
    ok: bool
    summary: str


class ChatResponse(BaseModel):
    session_id: int
    reply: str
    tool_trace: list[ToolTraceEntry] = []
    llm_provider: str
