"""Contract suite: auth repositories (plan 4.10)."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest

from library_manager.domains.common import Conflict, Email, NotFound, Role
from tests.builders import NOW, make_user_account


def test_account_get_not_found(uow_factory) -> None:
    with uow_factory() as uow:
        with pytest.raises(NotFound):
            uow.accounts.get(uuid4())


def test_account_add_then_get(uow_factory, seed) -> None:
    account = seed.account()
    with uow_factory() as uow:
        assert uow.accounts.get(account.id).email == account.email


def test_email_taken_respects_exclude(uow_factory, seed) -> None:
    account = seed.account()
    with uow_factory() as uow:
        assert uow.accounts.email_taken(account.email) is True
        assert uow.accounts.email_taken(account.email, exclude_user_id=account.id) is False
        assert uow.accounts.email_taken(Email("nobody@example.com")) is False


def test_duplicate_email_raises_conflict(uow_factory, seed) -> None:
    account = seed.account()

    with pytest.raises(Conflict) as exc:
        with uow_factory() as uow:
            uow.accounts.add(make_user_account(email=account.email))
    assert exc.value.code == "EMAIL_EXISTS"


def test_list_active_librarians_excludes_inactive_and_members(uow_factory, seed) -> None:
    lib = seed.account(role=Role.LIBRARIAN)
    seed.account(role=Role.LIBRARIAN, is_active=False)
    seed.account(role=Role.MEMBER)
    with uow_factory() as uow:
        assert [a.id for a in uow.accounts.list_active_librarians()] == [lib.id]


def test_session_find_and_revoke(uow_factory, seed) -> None:
    session = seed.session()
    with uow_factory() as uow:
        assert uow.sessions.find(session.id) is not None
        assert uow.sessions.find(uuid4()) is None
        uow.sessions.revoke(session.id, NOW)
    assert session.revoked_at == NOW


def test_revoke_all_for_user_returns_count(uow_factory, seed) -> None:
    account = seed.account()
    s1 = seed.session(user_id=account.id)
    s2 = seed.session(user_id=account.id)
    other = seed.session(user_id=uuid4())
    with uow_factory() as uow:
        count = uow.sessions.revoke_all_for_user(account.id, NOW)
    assert count == 2
    assert s1.revoked_at == NOW and s2.revoked_at == NOW
    assert other.revoked_at is None


def test_purge_expired_removes_only_before_cutoff(uow_factory, seed) -> None:
    old = seed.session(issued_at=NOW - timedelta(hours=2), expires_at=NOW - timedelta(hours=1))
    new = seed.session()  # expires at NOW + 30 min
    with uow_factory() as uow:
        removed = uow.sessions.purge_expired(NOW)
    assert removed == 1
    with uow_factory() as uow:
        assert uow.sessions.find(old.id) is None
        assert uow.sessions.find(new.id) is not None
