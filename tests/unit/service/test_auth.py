"""Unit tests for AuthServiceImpl (05-implementation-plan section 4.11)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest

from library_manager.domains.auth import UserAccount
from library_manager.domains.common import (
    Conflict,
    Email,
    Role,
    RuleViolation,
    Unauthenticated,
)
from library_manager.dto.app.auth import TokenClaims
from library_manager.service.impl.auth import AuthServiceImpl
from library_manager.service.security import TokenCodec
from tests.builders import make_member
from tests.fakes.in_memory import (
    FixedClock,
    InMemoryUnitOfWork,
    PlainHasher,
    SequentialIds,
    make_fake_world,
)


class FakeTokenCodec(TokenCodec):
    """Simple JSON-based token codec for tests."""

    def encode(self, claims: TokenClaims) -> str:
        data = {
            "session_id": str(claims.session_id),
            "user_id": str(claims.user_id),
            "role": claims.role.value,
            "issued_at": claims.issued_at.isoformat(),
            "expires_at": claims.expires_at.isoformat(),
        }
        return json.dumps(data)

    def decode(self, token: str) -> TokenClaims:
        try:
            data = json.loads(token)
            return TokenClaims(
                session_id=UUID(data["session_id"]),
                user_id=UUID(data["user_id"]),
                role=Role(data["role"]),
                issued_at=datetime.fromisoformat(data["issued_at"]),
                expires_at=datetime.fromisoformat(data["expires_at"]),
            )
        except Exception:
            raise Unauthenticated("TOKEN_INVALID", "Invalid token.") from None


@pytest.fixture
def base_time() -> datetime:
    return datetime(2026, 1, 1, 10, 0, 0, tzinfo=UTC)


@pytest.fixture
def fake_world(base_time: datetime) -> dict[str, Any]:
    return make_fake_world(now=base_time)


@pytest.fixture
def uow(fake_world: dict[str, Any]) -> InMemoryUnitOfWork:
    val: InMemoryUnitOfWork = fake_world["uow"]()
    return val


@pytest.fixture
def uow_factory(fake_world: dict[str, Any]) -> Any:
    return fake_world["uow"]


@pytest.fixture
def clock(fake_world: dict[str, Any]) -> FixedClock:
    val: FixedClock = fake_world["clock"]
    return val


@pytest.fixture
def ids(fake_world: dict[str, Any]) -> SequentialIds:
    val: SequentialIds = fake_world["ids"]
    return val


@pytest.fixture
def hasher(fake_world: dict[str, Any]) -> PlainHasher:
    val: PlainHasher = fake_world["hasher"]
    return val


@pytest.fixture
def token_codec() -> FakeTokenCodec:
    return FakeTokenCodec()


@pytest.fixture
def auth_service(
    uow_factory: Any,
    hasher: PlainHasher,
    token_codec: FakeTokenCodec,
    clock: FixedClock,
    ids: SequentialIds,
) -> AuthServiceImpl:
    return AuthServiceImpl(
        uow_factory=uow_factory,
        hasher=hasher,
        token_codec=token_codec,
        clock=clock,
        ids=ids,
        session_minutes=30,
    )


def test_login_success_returns_token_and_creates_session(
    uow: InMemoryUnitOfWork,
    auth_service: AuthServiceImpl,
    hasher: PlainHasher,
    ids: SequentialIds,
) -> None:
    # 4.11: Login success returns a token with expires_in of 1800 and creates one session.
    user_id = ids.new_id()
    account = UserAccount(
        id=user_id,
        email=Email("librarian@example.com"),
        password_hash=hasher.hash("secret123"),
        role=Role.LIBRARIAN,
    )
    with uow:
        uow.accounts.add(account)
        uow.commit()

    token_view = auth_service.login("librarian@example.com", "secret123")

    assert token_view.token_type == "Bearer"
    assert token_view.expires_in == 1800
    assert token_view.access_token

    # Verify session in repository
    with uow:
        sessions = uow.store.sessions
        assert len(sessions) == 1
        session = list(sessions.values())[0]
        assert session.user_id == user_id
        assert session.expires_at == token_view.expires_at


def test_login_with_unknown_email_or_wrong_password_raises_invalid_credentials(
    uow: InMemoryUnitOfWork,
    auth_service: AuthServiceImpl,
    hasher: PlainHasher,
    ids: SequentialIds,
) -> None:
    # 4.11: Unknown email and wrong password produce the same INVALID_CREDENTIALS error
    # (same code and detail).
    account = UserAccount(
        id=ids.new_id(),
        email=Email("user@example.com"),
        password_hash=hasher.hash("secret123"),
        role=Role.MEMBER,
    )
    with uow:
        uow.accounts.add(account)
        uow.commit()

    with pytest.raises(Unauthenticated) as exc1:
        auth_service.login("unknown@example.com", "secret123")
    assert exc1.value.code == "INVALID_CREDENTIALS"
    assert exc1.value.detail == "Invalid email or password."

    with pytest.raises(Unauthenticated) as exc2:
        auth_service.login("user@example.com", "wrongpass")
    assert exc2.value.code == "INVALID_CREDENTIALS"
    assert exc2.value.detail == "Invalid email or password."

    # Also invalid formatted email string produces the same INVALID_CREDENTIALS error
    with pytest.raises(Unauthenticated) as exc3:
        auth_service.login("not-an-email", "secret123")
    assert exc3.value.code == "INVALID_CREDENTIALS"
    assert exc3.value.detail == "Invalid email or password."


def test_login_inactive_account_gives_account_inactive(
    uow: InMemoryUnitOfWork,
    auth_service: AuthServiceImpl,
    hasher: PlainHasher,
    ids: SequentialIds,
) -> None:
    # 4.11: Inactive account gives ACCOUNT_INACTIVE.
    account = UserAccount(
        id=ids.new_id(),
        email=Email("inactive@example.com"),
        password_hash=hasher.hash("secret123"),
        role=Role.MEMBER,
        is_active=False,
    )
    with uow:
        uow.accounts.add(account)
        uow.commit()

    with pytest.raises(Unauthenticated) as exc:
        auth_service.login("inactive@example.com", "secret123")
    assert exc.value.code == "ACCOUNT_INACTIVE"


def test_authenticate_valid_token_gives_actor(
    uow: InMemoryUnitOfWork,
    auth_service: AuthServiceImpl,
    hasher: PlainHasher,
    ids: SequentialIds,
) -> None:
    # 4.11: authenticate: valid token gives an Actor (member has member_id, librarian has None)
    # 1. Librarian
    lib_acc = UserAccount(
        id=ids.new_id(),
        email=Email("lib@example.com"),
        password_hash=hasher.hash("secret"),
        role=Role.LIBRARIAN,
    )
    # 2. Member
    mem_user_id = ids.new_id()
    mem_id = ids.new_id()
    mem_acc = UserAccount(
        id=mem_user_id,
        email=Email("mem@example.com"),
        password_hash=hasher.hash("secret"),
        role=Role.MEMBER,
    )
    member = make_member(id=mem_id, user_id=mem_user_id, email="mem@example.com")

    with uow:
        uow.accounts.add(lib_acc)
        uow.accounts.add(mem_acc)
        uow.members.add(member)
        uow.commit()

    lib_token = auth_service.login("lib@example.com", "secret").access_token
    lib_actor = auth_service.authenticate(lib_token)
    assert lib_actor.user_id == lib_acc.id
    assert lib_actor.role == Role.LIBRARIAN
    assert lib_actor.member_id is None

    mem_token = auth_service.login("mem@example.com", "secret").access_token
    mem_actor = auth_service.authenticate(mem_token)
    assert mem_actor.user_id == mem_acc.id
    assert mem_actor.role == Role.MEMBER
    assert mem_actor.member_id == mem_id


def test_authenticate_garbage_gives_token_invalid(auth_service: AuthServiceImpl) -> None:
    with pytest.raises(Unauthenticated) as exc:
        auth_service.authenticate("not-a-valid-token")
    assert exc.value.code == "TOKEN_INVALID"


def test_authenticate_expiry_and_clock_advancement(
    uow: InMemoryUnitOfWork,
    auth_service: AuthServiceImpl,
    hasher: PlainHasher,
    clock: FixedClock,
    ids: SequentialIds,
) -> None:
    # 4.11: Advancing FixedClock by 29 min 59 s still works, 30 min fails, even after
    # activity (R13).
    account = UserAccount(
        id=ids.new_id(),
        email=Email("user@example.com"),
        password_hash=hasher.hash("secret"),
        role=Role.MEMBER,
    )
    with uow:
        uow.accounts.add(account)
        uow.commit()

    token = auth_service.login("user@example.com", "secret").access_token

    # Advancing 29 min 59 s still works
    clock.advance(minutes=29, seconds=59)
    actor = auth_service.authenticate(token)
    assert actor.user_id == account.id

    # 1 second later (total 30 min) fails with SESSION_EXPIRED
    clock.advance(seconds=1)
    with pytest.raises(Unauthenticated) as exc:
        auth_service.authenticate(token)
    assert exc.value.code == "SESSION_EXPIRED"


def test_authenticate_revoked_session_and_deactivated_account(
    uow: InMemoryUnitOfWork,
    auth_service: AuthServiceImpl,
    hasher: PlainHasher,
    ids: SequentialIds,
) -> None:
    # 4.11: revoked gives SESSION_REVOKED; after account is deactivated,
    # its token gives SESSION_REVOKED
    account = UserAccount(
        id=ids.new_id(),
        email=Email("user@example.com"),
        password_hash=hasher.hash("secret"),
        role=Role.MEMBER,
    )
    with uow:
        uow.accounts.add(account)
        uow.commit()

    token = auth_service.login("user@example.com", "secret").access_token
    actor = auth_service.authenticate(token)

    # Revoke session via logout
    auth_service.logout(actor)
    with pytest.raises(Unauthenticated) as exc:
        auth_service.authenticate(token)
    assert exc.value.code == "SESSION_REVOKED"

    # Login again, then deactivate account
    token2 = auth_service.login("user@example.com", "secret").access_token
    with uow:
        acc = uow.accounts.get(account.id)
        acc.deactivate()
        uow.accounts.update(acc)
        uow.commit()

    with pytest.raises(Unauthenticated) as exc2:
        auth_service.authenticate(token2)
    assert exc2.value.code == "SESSION_REVOKED"


def test_logout_revokes_only_current_session(
    uow: InMemoryUnitOfWork,
    auth_service: AuthServiceImpl,
    hasher: PlainHasher,
    ids: SequentialIds,
) -> None:
    # 4.11: logout revokes only the current session
    account = UserAccount(
        id=ids.new_id(),
        email=Email("user@example.com"),
        password_hash=hasher.hash("secret"),
        role=Role.LIBRARIAN,
    )
    with uow:
        uow.accounts.add(account)
        uow.commit()

    token1 = auth_service.login("user@example.com", "secret").access_token
    token2 = auth_service.login("user@example.com", "secret").access_token

    actor1 = auth_service.authenticate(token1)
    actor2 = auth_service.authenticate(token2)

    auth_service.logout(actor1)

    # token1 is revoked
    with pytest.raises(Unauthenticated):
        auth_service.authenticate(token1)

    # token2 is still valid
    assert auth_service.authenticate(token2).session_id == actor2.session_id


def test_change_password(
    uow: InMemoryUnitOfWork,
    auth_service: AuthServiceImpl,
    hasher: PlainHasher,
    ids: SequentialIds,
) -> None:
    # 4.11: change_password: wrong current gives CURRENT_PASSWORD_INCORRECT (409);
    # success revokes all of the user's sessions; new password equal to current is refused.
    account = UserAccount(
        id=ids.new_id(),
        email=Email("user@example.com"),
        password_hash=hasher.hash("old_secret"),
        role=Role.MEMBER,
    )
    with uow:
        uow.accounts.add(account)
        uow.commit()

    token1 = auth_service.login("user@example.com", "old_secret").access_token
    token2 = auth_service.login("user@example.com", "old_secret").access_token
    actor1 = auth_service.authenticate(token1)

    # Wrong current password
    with pytest.raises(Conflict) as exc1:
        auth_service.change_password(actor1, "wrong_pass", "new_secret")
    assert exc1.value.code == "CURRENT_PASSWORD_INCORRECT"

    # New password equal to current
    with pytest.raises(RuleViolation) as exc2:
        auth_service.change_password(actor1, "old_secret", "old_secret")
    assert exc2.value.code == "PASSWORD_UNCHANGED"

    # Successful change revokes all sessions
    auth_service.change_password(actor1, "old_secret", "brand_new_secret")

    with pytest.raises(Unauthenticated):
        auth_service.authenticate(token1)

    with pytest.raises(Unauthenticated):
        auth_service.authenticate(token2)

    # Can log in with new password
    token3 = auth_service.login("user@example.com", "brand_new_secret").access_token
    assert auth_service.authenticate(token3).user_id == account.id


def test_current_user_view(
    uow: InMemoryUnitOfWork,
    auth_service: AuthServiceImpl,
    hasher: PlainHasher,
    ids: SequentialIds,
) -> None:
    mem_user_id = ids.new_id()
    mem_id = ids.new_id()
    mem_acc = UserAccount(
        id=mem_user_id,
        email=Email("alice@example.com"),
        password_hash=hasher.hash("secret"),
        role=Role.MEMBER,
    )
    member = make_member(
        id=mem_id, user_id=mem_user_id, email="alice@example.com", full_name="Alice Smith"
    )

    with uow:
        uow.accounts.add(mem_acc)
        uow.members.add(member)
        uow.commit()

    token = auth_service.login("alice@example.com", "secret").access_token
    actor = auth_service.authenticate(token)

    view = auth_service.current_user(actor)
    assert view.id == mem_user_id
    assert view.email == "alice@example.com"
    assert view.role == Role.MEMBER
    assert view.member_id == mem_id
    assert view.full_name == "Alice Smith"
    assert view.session_expires_at > uow.clock.now()


def test_current_user_view_session_expired(
    uow: InMemoryUnitOfWork,
    auth_service: AuthServiceImpl,
    hasher: PlainHasher,
    clock: FixedClock,
    ids: SequentialIds,
) -> None:
    account = UserAccount(
        id=ids.new_id(),
        email=Email("user@example.com"),
        password_hash=hasher.hash("secret"),
        role=Role.MEMBER,
    )
    with uow:
        uow.accounts.add(account)
        uow.commit()

    token = auth_service.login("user@example.com", "secret").access_token
    actor = auth_service.authenticate(token)

    clock.advance(minutes=30)
    with pytest.raises(Unauthenticated) as exc:
        auth_service.current_user(actor)
    assert exc.value.code == "SESSION_EXPIRED"

