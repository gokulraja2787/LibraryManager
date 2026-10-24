"""Authentication service interface (04-interfaces section 7)."""

from __future__ import annotations

from typing import Protocol

from library_manager.dto.app.auth import CurrentUserView, TokenView
from library_manager.dto.common import Actor


class AuthService(Protocol):
    def login(self, email: str, password: str) -> TokenView: ...  # creates AuthSession, R13

    def authenticate(self, token: str) -> Actor: ...  # decode + session check, every request

    def logout(self, actor: Actor) -> None: ...  # revoke current session

    def change_password(
        self, actor: Actor, current: str, new: str
    ) -> None: ...  # revokes all sessions

    def current_user(self, actor: Actor) -> CurrentUserView: ...
