"""Application DTOs for the auth module: the login token and the current user."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from library_manager.domains.common import Role


@dataclass(frozen=True)
class TokenClaims:
    session_id: UUID  # jti
    user_id: UUID  # sub
    role: Role
    issued_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class TokenView:
    access_token: str
    token_type: str
    expires_in: int
    expires_at: datetime


@dataclass(frozen=True)
class CurrentUserView:
    id: UUID
    email: str
    role: Role
    member_id: UUID | None
    full_name: str | None
    session_expires_at: datetime
