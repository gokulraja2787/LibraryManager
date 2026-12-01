"""Authentication service implementation (04-interfaces section 7)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from uuid import UUID

from library_manager.domains.auth import AuthSession
from library_manager.domains.common import (
    Conflict,
    Email,
    NotFound,
    Role,
    RuleViolation,
    Unauthenticated,
)
from library_manager.dto.app.auth import CurrentUserView, TokenClaims, TokenView
from library_manager.dto.common import Actor
from library_manager.repositories.uow import AuthUoW
from library_manager.service.auth import AuthService
from library_manager.service.common import Clock, IdGenerator
from library_manager.service.security import PasswordHasher, TokenCodec


class AuthServiceImpl(AuthService):
    def __init__(
        self,
        uow_factory: Callable[[], AuthUoW],
        hasher: PasswordHasher,
        token_codec: TokenCodec,
        clock: Clock,
        ids: IdGenerator,
        session_minutes: int = 30,
    ) -> None:
        self._uow_factory = uow_factory
        self._hasher = hasher
        self._token_codec = token_codec
        self._clock = clock
        self._ids = ids
        self._session_minutes = session_minutes

    def login(self, email: str, password: str) -> TokenView:
        try:
            email_vo = Email(email)
        except RuleViolation:
            raise Unauthenticated("INVALID_CREDENTIALS", "Invalid email or password.") from None

        with self._uow_factory() as uow:
            account = uow.accounts.find_by_email(email_vo)
            if account is None or not self._hasher.verify(password, account.password_hash):
                raise Unauthenticated("INVALID_CREDENTIALS", "Invalid email or password.")

            if not account.is_active:
                raise Unauthenticated("ACCOUNT_INACTIVE", "Account is inactive.")

            now = self._clock.now()
            expires_at = now + timedelta(minutes=self._session_minutes)
            session = AuthSession(
                id=self._ids.new_id(),
                user_id=account.id,
                issued_at=now,
                expires_at=expires_at,
            )
            uow.sessions.add(session)
            uow.commit()

        claims = TokenClaims(
            session_id=session.id,
            user_id=account.id,
            role=account.role,
            issued_at=session.issued_at,
            expires_at=session.expires_at,
        )
        token = self._token_codec.encode(claims)
        return TokenView(
            access_token=token,
            token_type="Bearer",
            expires_in=self._session_minutes * 60,
            expires_at=session.expires_at,
        )

    def authenticate(self, token: str) -> Actor:
        claims = self._token_codec.decode(token)
        now = self._clock.now()

        with self._uow_factory() as uow:
            account = uow.accounts.get(claims.user_id)
            if not account.is_active:
                raise Unauthenticated("SESSION_REVOKED", "Session has been revoked.")

            session = uow.sessions.find(claims.session_id)
            if session is None or session.revoked_at is not None:
                raise Unauthenticated("SESSION_REVOKED", "Session has been revoked.")

            if not session.is_valid(now):
                raise Unauthenticated("SESSION_EXPIRED", "Session has expired.")

            member_id: UUID | None = None
            if account.role == Role.MEMBER:
                members_repo = getattr(uow, "members", None)
                if members_repo is not None:
                    try:
                        member = members_repo.get_by_user_id(account.id)
                        member_id = member.id
                    except NotFound:
                        member_id = None

            return Actor(
                user_id=account.id,
                role=account.role,
                member_id=member_id,
                session_id=session.id,
            )

    def logout(self, actor: Actor) -> None:
        with self._uow_factory() as uow:
            uow.sessions.revoke(actor.session_id, self._clock.now())
            uow.commit()

    def change_password(self, actor: Actor, current: str, new: str) -> None:
        with self._uow_factory() as uow:
            account = uow.accounts.get(actor.user_id)
            if not self._hasher.verify(current, account.password_hash):
                raise Conflict("CURRENT_PASSWORD_INCORRECT", "Current password is incorrect.")

            if current == new:
                raise RuleViolation(
                    "PASSWORD_UNCHANGED", "New password cannot be the same as current password."
                )

            account.password_hash = self._hasher.hash(new)
            uow.sessions.revoke_all_for_user(account.id, self._clock.now())
            uow.commit()

    def current_user(self, actor: Actor) -> CurrentUserView:
        with self._uow_factory() as uow:
            session = uow.sessions.find(actor.session_id)
            if session is None or not session.is_valid(self._clock.now()):
                raise Unauthenticated("SESSION_EXPIRED", "Session has expired.")

            account = uow.accounts.get(actor.user_id)
            full_name: str | None = None
            members_repo = getattr(uow, "members", None)
            if members_repo is not None and actor.member_id is not None:
                try:
                    member = members_repo.get(actor.member_id)
                    full_name = member.full_name
                except NotFound:
                    full_name = None

            return CurrentUserView(
                id=account.id,
                email=account.email.value,
                role=account.role,
                member_id=actor.member_id,
                full_name=full_name,
                session_expires_at=session.expires_at,
            )
