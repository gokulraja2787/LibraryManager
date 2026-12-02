"""Test fakes: an in-memory unit of work, repositories, and technical services.

These stand in for the SQLAlchemy implementation in unit tests. The repository
contract suites run against them (and later against SQL), so they must behave
like the real database (Liskov). They live here, never in ``impl/``, so they
can never be wired into production.

The UoW uses a working set: reads see committed data plus the current
transaction's in-flight data, writes are buffered, ``commit`` merges the working
set into the store, ``rollback`` discards it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4, uuid5

from library_manager.domains.auth import AuthSession, UserAccount
from library_manager.domains.common import (
    Barcode,
    Conflict,
    Email,
    Isbn,
    NotFound,
    Role,
)
from library_manager.domains.inventory import Book, BookCopy, CopyStatus
from library_manager.domains.member import (
    ContactChangeRequest,
    ContactChangeStatus,
    Loan,
    Member,
    Reservation,
    ReservationStatus,
)
from library_manager.domains.policy import LoanPolicy
from library_manager.domains.system import (
    JobRun,
    JobStatus,
    NotificationLogEntry,
    NotificationStatus,
)
from library_manager.dto.app.system import EmailMessage
from library_manager.events.base import DomainEvent, EventBus
from library_manager.events.impl.bus import InProcessEventBus
from library_manager.repositories.auth import SessionRepository, UserAccountRepository
from library_manager.repositories.inventory import BookRepository, CopyRepository
from library_manager.repositories.member import (
    ContactChangeRepository,
    LoanRepository,
    MemberRepository,
    ReservationRepository,
)
from library_manager.repositories.system import JobRunRepository, NotificationLogRepository
from library_manager.service.common import Clock, IdGenerator

# --------------------------------------------------------------------------- #
# Technical fakes
# --------------------------------------------------------------------------- #


class FixedClock:
    """A settable clock; ``advance`` moves it forward (plan: 'Today' is fixed)."""

    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now

    def today(self) -> date:
        return self._now.date()

    def advance(self, *, days: int = 0, hours: int = 0, minutes: int = 0, seconds: int = 0) -> None:
        self._now = self._now + timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)

    def set(self, now: datetime) -> None:
        self._now = now


class SequentialIds:
    """Deterministic, unique, ordered ids for reproducible tests."""

    _NAMESPACE = UUID("00000000-0000-0000-0000-000000000000")

    def __init__(self, start: int = 1) -> None:
        self._n = start

    def new_id(self) -> UUID:
        value = self._n
        self._n += 1
        return uuid5(self._NAMESPACE, f"seq-{value}")


class InMemoryNotifier:
    """Records sent mail; ``fail_next`` makes the next ``send`` raise once."""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []
        self._fail = False

    def fail_next(self) -> None:
        self._fail = True

    def send(self, message: EmailMessage) -> None:
        if self._fail:
            self._fail = False
            raise RuntimeError("Notifier down (test)")
        self.sent.append(message)


class PlainHasher:
    """A fast, salted hash for tests (not cryptographically secure)."""

    def hash(self, password: str) -> str:
        salt = uuid4().hex[:8]
        return f"plain:{salt}:{hash(salt + password) % (10**12)}"

    def verify(self, password: str, password_hash: str) -> bool:
        try:
            _, salt, value = password_hash.split(":", 2)
        except ValueError:
            return False
        return f"plain:{salt}:{hash(salt + password) % (10**12)}" == password_hash


# --------------------------------------------------------------------------- #
# Store (committed state)
# --------------------------------------------------------------------------- #


@dataclass
class _Store:
    books: dict[UUID, Book] = field(default_factory=dict)
    copies: dict[UUID, BookCopy] = field(default_factory=dict)
    members: dict[UUID, Member] = field(default_factory=dict)
    accounts: dict[UUID, UserAccount] = field(default_factory=dict)
    sessions: dict[UUID, AuthSession] = field(default_factory=dict)
    contact_changes: dict[UUID, ContactChangeRequest] = field(default_factory=dict)
    loans: dict[UUID, Loan] = field(default_factory=dict)
    reservations: dict[UUID, Reservation] = field(default_factory=dict)
    notifications: dict[str, NotificationLogEntry] = field(default_factory=dict)
    job_runs: dict[tuple[str, date], JobRun] = field(default_factory=dict)
    loan_history: dict[UUID, set[tuple[UUID, UUID]]] = field(default_factory=dict)
    copy_barcode_counter: int = 0
    membership_counter: int = 0


_KIND = {
    "book": "books",
    "copy": "copies",
    "member": "members",
    "account": "accounts",
    "session": "sessions",
    "contact_change": "contact_changes",
    "loan": "loans",
    "reservation": "reservations",
    "notification": "notifications",
    "job_run": "job_runs",
}


def _key_of(kind: str, ent: Any) -> Any:
    """Composite key for a kind: most are ``id``; notifications and job runs differ."""
    if kind == "notification":
        return ent.dedupe_key
    if kind == "job_run":
        return (ent.job_name, ent.run_date)
    return ent.id


# --------------------------------------------------------------------------- #
# Unit of work (working set)
# --------------------------------------------------------------------------- #


class InMemoryUnitOfWork:
    def __init__(
        self, store: _Store, event_bus: EventBus, clock: Clock, ids: IdGenerator, policy: LoanPolicy
    ) -> None:
        self._store = store
        self._event_bus = event_bus
        self._clock = clock
        self._ids = ids
        self._policy = policy
        # (kind, id) -> working copy; covers both added and modified entities
        self._working: dict[tuple[str, Any], Any] = {}
        # (kind, key) removals buffered until commit
        self._removed: set[tuple[str, Any]] = set()
        self._events: list[DomainEvent] = []
        self._lock_order: list[tuple[str, UUID | None]] = []

    # --- merged view: committed + in-flight -------------------------------
    def _merged(self, kind: str) -> dict:
        merged: dict = dict(getattr(self._store, _KIND[kind]))
        for (k, key), ent in self._working.items():
            if k == kind:
                merged[key] = ent
        for k, key in self._removed:
            if k == kind:
                merged.pop(key, None)
        return merged

    def read(self, kind: str, key: Any) -> Any:
        merged = self._merged(kind)
        try:
            ent = merged[key]
        except KeyError:
            raise NotFound("NOT_FOUND", f"{kind} {key} not found.") from None
        if (kind, key) not in self._working:
            self._working[(kind, key)] = replace(ent)
        return self._working[(kind, key)]

    def find(self, kind: str) -> list[Any]:
        return list(self._merged(kind).values())

    def add(self, kind: str, ent: Any) -> None:
        self._working[(kind, _key_of(kind, ent))] = ent

    def modify(self, kind: str, ent: Any) -> None:
        self._working[(kind, _key_of(kind, ent))] = ent

    def remove(self, kind: str, key: Any) -> None:
        self._removed.add((kind, key))
        self._working.pop((kind, key), None)

    def record_lock(self, what: str, id: UUID | None) -> None:
        self._lock_order.append((what, id))

    @property
    def lock_order(self) -> list[tuple[str, UUID | None]]:
        return self._lock_order

    # --- UoW protocol ------------------------------------------------------
    def __enter__(self) -> InMemoryUnitOfWork:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if exc_type is None:
            self.commit()
        else:
            self.rollback()

    def commit(self) -> None:
        for (kind, key), ent in self._working.items():
            table = getattr(self._store, _KIND[kind])
            table[key] = ent
            if kind == "loan":
                self._store.loan_history.setdefault(ent.book_id, set()).add(
                    (ent.book_id, ent.copy_id)
                )
        for kind, key in self._removed:
            getattr(self._store, _KIND[kind]).pop(key, None)
        self._working.clear()
        self._removed.clear()
        events, self._events = self._events, []
        self._event_bus.publish(events)

    def rollback(self) -> None:
        self._working.clear()
        self._removed.clear()
        self._events = []

    def record(self, event: DomainEvent) -> None:
        self._events.append(event)

    # --- convenience accessors (narrow UoW attributes) ---------------------
    @property
    def clock(self) -> Clock:
        return self._clock

    @property
    def ids(self) -> IdGenerator:
        return self._ids

    @property
    def policy(self) -> LoanPolicy:
        return self._policy

    @property
    def store(self) -> _Store:
        return self._store

    # repositories (bound to this uow) --------------------------------------
    @property
    def books(self) -> InMemoryBookRepository:
        return InMemoryBookRepository(self)

    @property
    def copies(self) -> InMemoryCopyRepository:
        return InMemoryCopyRepository(self)

    @property
    def members(self) -> InMemoryMemberRepository:
        return InMemoryMemberRepository(self)

    @property
    def contact_changes(self) -> InMemoryContactChangeRepository:
        return InMemoryContactChangeRepository(self)

    @property
    def loans(self) -> InMemoryLoanRepository:
        return InMemoryLoanRepository(self)

    @property
    def reservations(self) -> InMemoryReservationRepository:
        return InMemoryReservationRepository(self)

    @property
    def accounts(self) -> InMemoryUserAccountRepository:
        return InMemoryUserAccountRepository(self)

    @property
    def sessions(self) -> InMemorySessionRepository:
        return InMemorySessionRepository(self)

    @property
    def notifications(self) -> InMemoryNotificationLogRepository:
        return InMemoryNotificationLogRepository(self)

    @property
    def job_runs(self) -> InMemoryJobRunRepository:
        return InMemoryJobRunRepository(self)


# --------------------------------------------------------------------------- #
# Repository fakes
# --------------------------------------------------------------------------- #


class InMemoryBookRepository(BookRepository):
    def __init__(self, uow: InMemoryUnitOfWork) -> None:
        self._uow = uow

    def get(self, book_id: UUID) -> Book:
        return self._uow.read("book", book_id)

    def find_by_isbn(self, isbn: Isbn) -> Book | None:
        for book in self._uow.find("book"):
            if book.isbn == isbn:
                return book
        return None

    def add(self, book: Book) -> None:
        if self.find_by_isbn(book.isbn) is not None:
            raise Conflict("ISBN_EXISTS", f"A book with ISBN {book.isbn.value} already exists.")
        self._uow.add("book", book)

    def update(self, book: Book) -> None:
        self._uow.modify("book", book)

    def delete(self, book: Book) -> None:
        self._uow.remove("book", book.id)

    def has_loan_history(self, book_id: UUID) -> bool:
        return bool(self._uow.store.loan_history.get(book_id))


class InMemoryCopyRepository(CopyRepository):
    def __init__(self, uow: InMemoryUnitOfWork) -> None:
        self._uow = uow

    def get(self, copy_id: UUID) -> BookCopy:
        return self._uow.read("copy", copy_id)

    def get_for_update(self, copy_id: UUID) -> BookCopy:
        self._uow.record_lock("copy", copy_id)
        copy = self.get(copy_id)
        self._uow.modify("copy", copy)
        return copy

    def get_by_barcode_for_update(self, barcode: Barcode) -> BookCopy:
        self._uow.record_lock("copy", None)
        found = self.find_by_barcode(barcode)
        if found is None:
            raise NotFound("NOT_FOUND", f"No copy with barcode {barcode.value}.")
        # stage a working copy so a rollback cannot leak the mutation
        copy = self.get(found.id)
        self._uow.modify("copy", copy)
        return copy

    def find_by_barcode(self, barcode: Barcode) -> BookCopy | None:
        for copy in self._uow.find("copy"):
            if copy.barcode == barcode:
                return copy
        return None

    def list_for_book(self, book_id: UUID) -> list[BookCopy]:
        return [c for c in self._uow.find("copy") if c.book_id == book_id]

    def count_available(self, book_id: UUID) -> int:
        return sum(
            1
            for c in self._uow.find("copy")
            if c.book_id == book_id and c.status is CopyStatus.AVAILABLE
        )

    def add(self, copy: BookCopy) -> None:
        if self.find_by_barcode(copy.barcode) is not None:
            raise Conflict("BARCODE_EXISTS", f"A copy with barcode {copy.barcode.value} exists.")
        self._uow.add("copy", copy)

    def delete(self, copy: BookCopy) -> None:
        self._uow.remove("copy", copy.id)

    def next_barcode(self) -> Barcode:
        self._uow.store.copy_barcode_counter += 1
        return Barcode(f"BC-{self._uow.store.copy_barcode_counter:06d}")


class InMemoryMemberRepository(MemberRepository):
    def __init__(self, uow: InMemoryUnitOfWork) -> None:
        self._uow = uow

    def get(self, member_id: UUID) -> Member:
        return self._uow.read("member", member_id)

    def get_for_update(self, member_id: UUID) -> Member:
        self._uow.record_lock("member", member_id)
        member = self.get(member_id)
        self._uow.modify("member", member)
        return member

    def get_by_user_id(self, user_id: UUID) -> Member:
        for member in self._uow.find("member"):
            if member.user_id == user_id:
                return member
        raise NotFound("NOT_FOUND", f"No member for user {user_id}.")

    def add(self, member: Member) -> None:
        self._uow.add("member", member)

    def update(self, member: Member) -> None:
        self._uow.modify("member", member)

    def next_membership_no(self) -> str:
        self._uow.store.membership_counter += 1
        return f"M-{self._uow.store.membership_counter:06d}"


class InMemoryContactChangeRepository(ContactChangeRepository):
    def __init__(self, uow: InMemoryUnitOfWork) -> None:
        self._uow = uow

    def get(self, request_id: UUID) -> ContactChangeRequest:
        return self._uow.read("contact_change", request_id)

    def get_for_update(self, request_id: UUID) -> ContactChangeRequest:
        req = self.get(request_id)
        self._uow.modify("contact_change", req)
        return req

    def find_pending_for_member(self, member_id: UUID) -> ContactChangeRequest | None:
        for req in self._uow.find("contact_change"):
            if req.member_id == member_id and req.status is ContactChangeStatus.PENDING:
                return req
        return None

    def add(self, request: ContactChangeRequest) -> None:
        if self.find_pending_for_member(request.member_id) is not None:
            raise Conflict(
                "CONTACT_CHANGE_PENDING", "This member already has a pending contact change."
            )
        self._uow.add("contact_change", request)

    def update(self, request: ContactChangeRequest) -> None:
        self._uow.modify("contact_change", request)


class InMemoryLoanRepository(LoanRepository):
    def __init__(self, uow: InMemoryUnitOfWork) -> None:
        self._uow = uow

    def get(self, loan_id: UUID) -> Loan:
        return self._uow.read("loan", loan_id)

    def get_for_update(self, loan_id: UUID) -> Loan:
        self._uow.record_lock("loan", loan_id)
        loan = self.get(loan_id)
        self._uow.modify("loan", loan)
        return loan

    def get_active_for_copy_for_update(self, copy_id: UUID) -> Loan | None:
        found = self.find_active_by_copy(copy_id)
        self._uow.record_lock("loan", found.id if found is not None else None)
        if found is None:
            return None
        loan = self.get(found.id)
        self._uow.modify("loan", loan)
        return loan

    def find_active_by_copy(self, copy_id: UUID) -> Loan | None:
        for loan in self._uow.find("loan"):
            if loan.copy_id == copy_id and loan.returned_at is None:
                return loan
        return None

    def count_active(self, member_id: UUID) -> int:
        return sum(
            1
            for loan in self._uow.find("loan")
            if loan.member_id == member_id and loan.returned_at is None
        )

    def has_overdue(self, member_id: UUID, today: date) -> bool:
        return any(
            loan.member_id == member_id and loan.returned_at is None and loan.due_date < today
            for loan in self._uow.find("loan")
        )

    def has_other_overdue(self, member_id: UUID, exclude_loan_id: UUID, today: date) -> bool:
        return any(
            loan.member_id == member_id
            and loan.id != exclude_loan_id
            and loan.returned_at is None
            and loan.due_date < today
            for loan in self._uow.find("loan")
        )

    def has_active_loan_of_book(self, member_id: UUID, book_id: UUID) -> bool:
        return any(
            loan.member_id == member_id and loan.book_id == book_id and loan.returned_at is None
            for loan in self._uow.find("loan")
        )

    def list_overdue(self, today: date) -> list[Loan]:
        return [
            item
            for item in self._uow.find("loan")
            if item.returned_at is None and item.due_date < today
        ]

    def add(self, loan: Loan) -> None:
        if self.find_active_by_copy(loan.copy_id) is not None:
            raise Conflict("COPY_NOT_AVAILABLE", "This copy already has an active loan.")
        self._uow.add("loan", loan)

    def update(self, loan: Loan) -> None:
        self._uow.modify("loan", loan)


class InMemoryReservationRepository(ReservationRepository):
    def __init__(self, uow: InMemoryUnitOfWork) -> None:
        self._uow = uow

    def get(self, reservation_id: UUID) -> Reservation:
        return self._uow.read("reservation", reservation_id)

    def get_for_update(self, reservation_id: UUID) -> Reservation:
        self._uow.record_lock("reservation", reservation_id)
        res = self.get(reservation_id)
        self._uow.modify("reservation", res)
        return res

    def find_open(self, member_id: UUID, book_id: UUID) -> Reservation | None:
        for r in self._uow.find("reservation"):
            if (
                r.member_id == member_id
                and r.book_id == book_id
                and r.status in (ReservationStatus.WAITING, ReservationStatus.READY)
            ):
                return r
        return None

    def find_ready_for(self, member_id: UUID, copy_id: UUID) -> Reservation | None:
        for r in self._uow.find("reservation"):
            if (
                r.member_id == member_id
                and r.copy_id == copy_id
                and r.status is ReservationStatus.READY
            ):
                return r
        return None

    def next_waiting_for_update(self, book_id: UUID) -> Reservation | None:
        waiting = [
            r
            for r in self._uow.find("reservation")
            if r.book_id == book_id and r.status is ReservationStatus.WAITING
        ]
        oldest = min(waiting, key=lambda r: r.reserved_at) if waiting else None
        self._uow.record_lock("reservation", oldest.id if oldest is not None else None)
        if oldest is None:
            return None
        # stage a working copy so a rollback cannot leak the mutation
        res = self.get(oldest.id)
        self._uow.modify("reservation", res)
        return res

    def has_waiting(self, book_id: UUID) -> bool:
        return any(
            r.book_id == book_id and r.status is ReservationStatus.WAITING
            for r in self._uow.find("reservation")
        )

    def has_open_for_book(self, book_id: UUID) -> bool:
        return any(
            r.book_id == book_id
            and r.status in (ReservationStatus.WAITING, ReservationStatus.READY)
            for r in self._uow.find("reservation")
        )

    def list_ready_expired(self, now: datetime) -> list[Reservation]:
        return [
            r
            for r in self._uow.find("reservation")
            if r.status is ReservationStatus.READY
            and r.pickup_deadline is not None
            and r.pickup_deadline <= now
        ]

    def add(self, reservation: Reservation) -> None:
        if self.find_open(reservation.member_id, reservation.book_id) is not None:
            raise Conflict("DUPLICATE_RESERVATION", "This member already has an open reservation.")
        self._uow.add("reservation", reservation)

    def update(self, reservation: Reservation) -> None:
        self._uow.modify("reservation", reservation)


class InMemoryUserAccountRepository(UserAccountRepository):
    def __init__(self, uow: InMemoryUnitOfWork) -> None:
        self._uow = uow

    def get(self, user_id: UUID) -> UserAccount:
        return self._uow.read("account", user_id)

    def find_by_email(self, email: Email) -> UserAccount | None:
        for account in self._uow.find("account"):
            if account.email == email:
                return account
        return None

    def email_taken(self, email: Email, exclude_user_id: UUID | None = None) -> bool:
        return any(
            account.email == email and account.id != exclude_user_id
            for account in self._uow.find("account")
        )

    def list_active_librarians(self) -> list[UserAccount]:
        return [a for a in self._uow.find("account") if a.role is Role.LIBRARIAN and a.is_active]

    def add(self, account: UserAccount) -> None:
        if self.email_taken(account.email):
            raise Conflict("EMAIL_EXISTS", f"Email {account.email.value} is already taken.")
        self._uow.add("account", account)

    def update(self, account: UserAccount) -> None:
        self._uow.modify("account", account)


class InMemorySessionRepository(SessionRepository):
    def __init__(self, uow: InMemoryUnitOfWork) -> None:
        self._uow = uow

    def add(self, session: AuthSession) -> None:
        self._uow.add("session", session)

    def find(self, session_id: UUID) -> AuthSession | None:
        for s in self._uow.find("session"):
            if s.id == session_id:
                return s
        return None

    def revoke(self, session_id: UUID, at: datetime) -> None:
        session = self.find(session_id)
        if session is not None:
            session.revoked_at = at
            self._uow.modify("session", session)

    def revoke_all_for_user(self, user_id: UUID, at: datetime) -> int:
        count = 0
        for session in self._uow.find("session"):
            if session.user_id == user_id and session.revoked_at is None:
                session.revoked_at = at
                self._uow.modify("session", session)
                count += 1
        return count

    def purge_expired(self, before: datetime) -> int:
        doomed = [s for s in self._uow.find("session") if s.expires_at < before]
        for session in doomed:
            self._uow.remove("session", session.id)
        return len(doomed)


class InMemoryNotificationLogRepository(NotificationLogRepository):
    def __init__(self, uow: InMemoryUnitOfWork) -> None:
        self._uow = uow

    def get(self, notification_id: UUID) -> NotificationLogEntry:
        for e in self._uow.find("notification"):
            if e.id == notification_id:
                return e
        raise NotFound("NOT_FOUND", f"Notification {notification_id} not found.")

    def try_claim(self, entry: NotificationLogEntry) -> bool:
        if self.find_by_dedupe_key(entry.dedupe_key) is not None:
            return False
        self._uow.add("notification", entry)
        return True

    def mark(self, dedupe_key: str, status: NotificationStatus, at: datetime) -> None:
        entry = self.find_by_dedupe_key(dedupe_key)
        if entry is None:
            return
        if status is NotificationStatus.SENT:
            entry.status = status
            entry.sent_at = at
        else:
            entry.status = status
        self._uow.modify("notification", entry)

    def find_by_dedupe_key(self, dedupe_key: str) -> NotificationLogEntry | None:
        for e in self._uow.find("notification"):
            if e.dedupe_key == dedupe_key:
                return e
        return None


class InMemoryJobRunRepository(JobRunRepository):
    def __init__(self, uow: InMemoryUnitOfWork) -> None:
        self._uow = uow

    def try_start(self, job_name: str, run_date: date, at: datetime) -> JobRun | None:
        for run in self._uow.find("job_run"):
            if (
                run.job_name == job_name
                and run.run_date == run_date
                and run.status
                in (
                    JobStatus.RUNNING,
                    JobStatus.SUCCEEDED,
                )
            ):
                return None
        run = JobRun(
            id=uuid4(),
            job_name=job_name,
            run_date=run_date,
            status=JobStatus.RUNNING,
            started_at=at,
        )
        self._uow.add("job_run", run)
        return run

    def finish(
        self, run: JobRun, status: JobStatus, stats: Mapping[str, int], at: datetime
    ) -> None:
        run.status = status
        run.finished_at = at
        run.stats = dict(stats)
        self._uow.modify("job_run", run)


# --------------------------------------------------------------------------- #
# Convenience factory
# --------------------------------------------------------------------------- #


def make_fake_world(*, now: datetime, policy: LoanPolicy | None = None) -> dict[str, Any]:
    """Build a connected in-memory world for tests.

    Returns a dict with ``store`` (committed state), ``uow`` (factory),
    ``clock``, ``ids``, ``bus``, ``notifier``, ``hasher``, ``policy``.
    """
    store = _Store()
    clock = FixedClock(now)
    ids = SequentialIds()
    bus = InProcessEventBus()
    notifier = InMemoryNotifier()
    hasher = PlainHasher()
    policy = policy or LoanPolicy()

    def make_uow() -> InMemoryUnitOfWork:
        return InMemoryUnitOfWork(store, bus, clock, ids, policy)

    return {
        "store": store,
        "uow": make_uow,
        "clock": clock,
        "ids": ids,
        "bus": bus,
        "notifier": notifier,
        "hasher": hasher,
        "policy": policy,
    }


__all__ = [
    "FixedClock",
    "SequentialIds",
    "InMemoryNotifier",
    "PlainHasher",
    "InMemoryUnitOfWork",
    "make_fake_world",
]
