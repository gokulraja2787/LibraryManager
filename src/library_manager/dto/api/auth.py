"""API models for /auth (mirror openapi.yaml)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import Field

from library_manager.dto.api.common import ApiModel, Role


class HealthStatus(ApiModel):
    status: str  # "ok"


class LoginRequest(ApiModel):
    email: str
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(ApiModel):
    access_token: str
    token_type: str  # "bearer"
    expires_in: int = Field(ge=1)
    expires_at: datetime


class CurrentUser(ApiModel):
    id: UUID
    email: str
    role: Role
    member_id: UUID | None
    full_name: str | None
    session_expires_at: datetime


class PasswordChange(ApiModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)
