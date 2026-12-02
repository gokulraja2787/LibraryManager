"""The (narrow) unit-of-work protocols (04-interfaces section 4).

Each service implementation depends on a narrow ``...UoW`` listing only the
repositories it uses (Interface Segregation); ``SqlAlchemyUnitOfWork``
implements all of them. ``get`` raises ``NotFound``; ``find_...`` returns ``None``.
"""

from __future__ import annotations

from typing import Protocol, Self

from library_manager.events.base import DomainEvent

from .auth import SessionRepository, UserAccountRepository
from .inventory import BookRepository, CopyRepository
from .member import ContactChangeRepository, LoanRepository, MemberRepository, ReservationRepository
from .system import JobRunRepository, NotificationLogRepository


class UnitOfWork(Protocol):
    def __enter__(self) -> Self: ...

    def __exit__(self, *exc: object) -> None: ...  # rolls back if commit() was not called

    def commit(self) -> None: ...  # commit, then publish collected events

    def rollback(self) -> None: ...

    def record(self, event: DomainEvent) -> None: ...


class InventoryUoW(UnitOfWork, Protocol):
    books: BookRepository
    copies: CopyRepository
    reservations: ReservationRepository  # R8: remove_book checks for open reservations


class MembersUoW(UnitOfWork, Protocol):
    members: MemberRepository
    accounts: UserAccountRepository
    sessions: SessionRepository
    loans: LoanRepository  # change_status counts active loans before allowing CLOSED (R12)
    contact_changes: ContactChangeRepository


class CirculationUoW(UnitOfWork, Protocol):
    members: MemberRepository
    copies: CopyRepository
    loans: LoanRepository
    reservations: ReservationRepository
    books: BookRepository  # ReturnOutcome carries the book of the returned loan


class AuthUoW(UnitOfWork, Protocol):
    accounts: UserAccountRepository
    sessions: SessionRepository


class SystemUoW(UnitOfWork, Protocol):
    notifications: NotificationLogRepository
    job_runs: JobRunRepository
