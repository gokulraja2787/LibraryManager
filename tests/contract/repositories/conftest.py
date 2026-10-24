"""Shared fixtures for the repository contract suites (plan section 4.10).

The suites run against whatever the ``repository_world`` factory produces.
Phase 3 provides the in-memory factory; phase 6 adds a SQL one with no change
to the tests (Liskov: the fakes must behave like the real database).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest

from library_manager.domains.auth import AuthSession, UserAccount
from library_manager.domains.inventory import Book, BookCopy
from library_manager.domains.member import (
    Loan,
    Member,
    Reservation,
)
from library_manager.domains.system import (
    NotificationLogEntry,
)
from tests.builders import (
    make_book,
    make_book_copy,
    make_loan,
    make_member,
    make_notification_entry,
    make_reservation,
)

START = datetime(2026, 10, 24, 10, 0, tzinfo=UTC)


@dataclass
class Seed:
    """Inserts entities straight into the store (bypasses uniqueness checks)."""

    world: Any
    _ids: dict[str, UUID] = field(default_factory=dict)

    @property
    def store(self) -> Any:
        return self.world["store"]

    def book(self, **kw: Any) -> Book:
        b = make_book(**kw)
        self.store.books[b.id] = b
        return b

    def copy(self, book_id: UUID | None = None, **kw: Any) -> BookCopy:
        if book_id is None:
            book_id = self.book().id
        c = make_book_copy(book_id=book_id, **kw)
        self.store.copies[c.id] = c
        return c

    def member(self, **kw: Any) -> Member:
        m = make_member(**kw)
        self.store.members[m.id] = m
        return m

    def account(self, **kw: Any) -> UserAccount:
        from tests.builders import make_user_account

        a = make_user_account(**kw)
        self.store.accounts[a.id] = a
        return a

    def loan(self, **kw: Any) -> Loan:
        loan = make_loan(**kw)
        self.store.loans[loan.id] = loan
        self.store.loan_history.setdefault(loan.book_id, set()).add((loan.book_id, loan.copy_id))
        return loan

    def reservation(self, **kw: Any) -> Reservation:
        r = make_reservation(**kw)
        self.store.reservations[r.id] = r
        return r

    def session(self, **kw: Any) -> AuthSession:
        from tests.builders import make_auth_session

        s = make_auth_session(**kw)
        self.store.sessions[s.id] = s
        return s

    def notification(self, **kw: Any) -> NotificationLogEntry:
        e = make_notification_entry(**kw)
        self.store.notifications[e.dedupe_key] = e
        return e


@pytest.fixture(params=["memory"])
def repository_world(request: pytest.FixtureRequest) -> Iterator[Any]:
    if request.param == "memory":
        from tests.fakes.in_memory import make_fake_world

        yield make_fake_world(now=START)
        return
    raise AssertionError(f"unknown factory {request.param!r}")


@pytest.fixture
def seed(repository_world: Any) -> Seed:
    return Seed(repository_world)


@pytest.fixture
def uow_factory(repository_world: Any) -> Any:
    return repository_world["uow"]


@pytest.fixture
def clock(repository_world: Any) -> Any:
    return repository_world["clock"]
