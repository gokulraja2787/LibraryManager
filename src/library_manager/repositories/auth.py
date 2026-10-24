"""Auth repository interfaces (04-interfaces section 4)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from library_manager.domains.auth import AuthSession, UserAccount
from library_manager.domains.common import Email


class UserAccountRepository(Protocol):
    def get(self, user_id: UUID) -> UserAccount: ...

    def find_by_email(self, email: Email) -> UserAccount | None: ...

    def email_taken(self, email: Email, exclude_user_id: UUID | None = None) -> bool: ...

    def list_active_librarians(self) -> Sequence[UserAccount]: ...

    def add(self, account: UserAccount) -> None: ...


class SessionRepository(Protocol):
    def add(self, session: AuthSession) -> None: ...

    def find(self, session_id: UUID) -> AuthSession | None: ...

    def revoke(self, session_id: UUID, at: datetime) -> None: ...

    def revoke_all_for_user(self, user_id: UUID, at: datetime) -> int: ...

    def purge_expired(self, before: datetime) -> int: ...
