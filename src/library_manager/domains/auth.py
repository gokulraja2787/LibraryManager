"""Auth entities: ``UserAccount`` and ``AuthSession``."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from library_manager.domains.common import Email, Role


@dataclass
class UserAccount:
    id: UUID
    email: Email
    password_hash: str
    role: Role
    is_active: bool = True

    def deactivate(self) -> None:
        self.is_active = False

    def activate(self) -> None:
        self.is_active = True


@dataclass
class AuthSession:
    """One login. Fixed lifetime (R13): nothing here extends ``expires_at``."""

    id: UUID
    user_id: UUID
    issued_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None

    def is_valid(self, now: datetime) -> bool:
        return self.revoked_at is None and now < self.expires_at
