"""Shared builders for domain entities.

Each ``make_*`` returns a valid entity with sensible defaults; tests override
only the fields they care about. No implicit clocks: all times are explicit.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from library_manager.domains.auth import AuthSession, UserAccount
from library_manager.domains.common import Barcode, Email, Isbn, Phone, Role
from library_manager.domains.inventory import Book, BookCopy, CopyStatus
from library_manager.domains.member import (
    ContactChangeRequest,
    ContactChanges,
    Loan,
    Member,
    MemberStatus,
    Reservation,
    ReservationStatus,
)
from library_manager.domains.policy import LoanPolicy
from library_manager.domains.system import (
    JobRun,
    JobStatus,
    NotificationKind,
    NotificationLogEntry,
    NotificationStatus,
)

POLICY = LoanPolicy()
TODAY = date(2026, 10, 24)
NOW = datetime(2026, 10, 24, 10, 0, tzinfo=UTC)
SESSION_LIFETIME = timedelta(minutes=30)


def make_book(**overrides: Any) -> Book:
    fields: dict[str, Any] = {
        "id": uuid4(),
        "isbn": Isbn("9780132350884"),
        "title": "Clean Code",
        "author": "Robert C. Martin",
    }
    return Book(**{**fields, **overrides})


def make_book_copy(status: CopyStatus = CopyStatus.AVAILABLE, **overrides: Any) -> BookCopy:
    fields: dict[str, Any] = {
        "id": uuid4(),
        "book_id": uuid4(),
        "barcode": Barcode("BC-0001"),
        "acquired_on": TODAY,
        "status": status,
    }
    return BookCopy(**{**fields, **overrides})


def make_member(status: MemberStatus = MemberStatus.ACTIVE, **overrides: Any) -> Member:
    fields: dict[str, Any] = {
        "id": uuid4(),
        "user_id": uuid4(),
        "membership_no": "M-000123",
        "full_name": "Ada Lovelace",
        "email": Email("ada@example.com"),
        "phone": Phone("+441234567890"),
        "address": "1 Analytical Way",
        "status": status,
        "enrolled_on": date(2026, 1, 1),
    }
    return Member(**{**fields, **overrides})


def make_loan(
    *,
    renewals: int = 0,
    issued_on: date = TODAY,
    returned_at: datetime | None = None,
    **overrides: Any,
) -> Loan:
    """An active loan issued on ``issued_on`` and renewed ``renewals`` times that day."""
    performed_by = uuid4()
    issued_at = datetime.combine(issued_on, NOW.timetz())
    fields: dict[str, Any] = {
        "id": uuid4(),
        "member_id": uuid4(),
        "copy_id": uuid4(),
        "book_id": uuid4(),
        "issued_at": issued_at,
        "today": issued_on,
        "performed_by": performed_by,
        "policy": POLICY,
        "version_id": uuid4(),
    }
    loan = Loan.issue(**{**fields, **overrides})
    for _ in range(renewals):
        loan.renew(
            today=issued_on,
            performed_by=performed_by,
            created_at=issued_at,
            policy=POLICY,
            has_waiting=False,
            version_id=uuid4(),
        )
    loan.returned_at = returned_at
    return loan


def make_reservation(
    status: ReservationStatus = ReservationStatus.WAITING, **overrides: Any
) -> Reservation:
    fields: dict[str, Any] = {
        "id": uuid4(),
        "member_id": uuid4(),
        "book_id": uuid4(),
        "status": status,
        "reserved_at": NOW,
    }
    if status in (ReservationStatus.READY, ReservationStatus.FULFILLED):
        fields["copy_id"] = uuid4()
        fields["ready_at"] = NOW
        fields["pickup_deadline"] = NOW + timedelta(days=3)
    return Reservation(**{**fields, **overrides})


def make_contact_change_request(
    member: Member | None = None,
    changes: ContactChanges | None = None,
    request_id: UUID | None = None,
) -> ContactChangeRequest:
    return ContactChangeRequest.submit(
        id=request_id or uuid4(),
        member=member or make_member(),
        changes=changes or ContactChanges(address="2 Engine Street"),
        now=NOW,
    )


def make_user_account(**overrides: Any) -> UserAccount:
    fields: dict[str, Any] = {
        "id": uuid4(),
        "email": Email("ada@example.com"),
        "password_hash": "hash",
        "role": Role.MEMBER,
    }
    return UserAccount(**{**fields, **overrides})


def make_auth_session(
    *, user_id: UUID | None = None, **overrides: Any
) -> AuthSession:
    fields: dict[str, Any] = {
        "id": uuid4(),
        "user_id": user_id or uuid4(),
        "issued_at": NOW,
        "expires_at": NOW + SESSION_LIFETIME,
    }
    return AuthSession(**{**fields, **overrides})


def make_notification_entry(**overrides: Any) -> NotificationLogEntry:
    fields: dict[str, Any] = {
        "id": uuid4(),
        "dedupe_key": "overdue:abc:2026-10-24",
        "kind": NotificationKind.OVERDUE_REMINDER,
        "recipient_user_id": uuid4(),
        "recipient_email": Email("ada@example.com"),
        "subject": "Overdue",
        "body": "Please return your book.",
        "context": {},
        "status": NotificationStatus.FAILED,
    }
    return NotificationLogEntry(**{**fields, **overrides})


def make_job_run(status: JobStatus = JobStatus.RUNNING, **overrides: Any) -> JobRun:
    fields: dict[str, Any] = {
        "id": uuid4(),
        "job_name": "overdue_reminders",
        "run_date": TODAY,
        "status": status,
        "started_at": NOW,
    }
    return JobRun(**{**fields, **overrides})
