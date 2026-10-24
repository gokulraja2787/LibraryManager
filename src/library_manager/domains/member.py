"""Member-context entities: ``Member``, ``Loan``, ``Reservation`` and the contact-change workflow.

State changes live on the entity so every rule is in one place (04-interfaces
section 5). All violations are ``RuleViolation``; the API maps them to HTTP by code.
Nothing here reads a clock: every time is passed in.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from library_manager.domains.common import Email, Phone, RuleViolation
from library_manager.domains.policy import LoanPolicy

# --------------------------------------------------------------------------- #
# Contact changes
# --------------------------------------------------------------------------- #


class Unset:
    """Type of the ``UNSET`` sentinel: "this field is not part of the change"."""

    def __repr__(self) -> str:
        return "UNSET"


UNSET = Unset()


@dataclass(frozen=True)
class ContactChanges:
    """A partial update of a member's contact details (never the name, R12a).

    Each field is tri-state: ``UNSET`` leaves it alone, ``None`` clears an optional
    field, any other value sets it. The email is mandatory (it is the login), so it
    can be set but not cleared.
    """

    email: Email | Unset = UNSET
    phone: Phone | Unset | None = UNSET
    address: str | Unset | None = UNSET

    def __post_init__(self) -> None:
        if self.email is None:
            raise RuleViolation("VALIDATION_ERROR", "The email address cannot be cleared.")

    def pairs(self) -> tuple[tuple[str, str | None], ...]:
        """The fields that are set, as ``(name, plain value)``; ``None`` means cleared."""
        out: list[tuple[str, str | None]] = []
        for name in ("email", "phone", "address"):
            value = getattr(self, name)
            if isinstance(value, Unset):
                continue
            out.append((name, value.value if isinstance(value, Email | Phone) else value))
        return tuple(out)


class MemberStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    CLOSED = "CLOSED"


@dataclass
class Member:
    id: UUID
    user_id: UUID
    membership_no: str
    full_name: str
    email: Email
    status: MemberStatus
    enrolled_on: date
    version: int = 1
    phone: Phone | None = None
    address: str | None = None

    def ensure_can_borrow(self) -> None:
        """R3 (status part): only an ``ACTIVE`` member can borrow or renew."""
        if self.status is not MemberStatus.ACTIVE:
            raise RuleViolation(
                "MEMBER_NOT_ACTIVE", f"The member is {self.status} and cannot borrow."
            )

    def update_contact(self, changes: ContactChanges) -> None:
        """Apply the fields that are set in ``changes``; leave the rest untouched."""
        if not isinstance(changes.email, Unset):
            self.email = changes.email
        if not isinstance(changes.phone, Unset):
            self.phone = changes.phone
        if not isinstance(changes.address, Unset):
            self.address = changes.address

    def change_status(self, target: MemberStatus, active_loans: int) -> None:
        if target is MemberStatus.CLOSED and active_loans > 0:
            raise RuleViolation(
                "MEMBER_HAS_ACTIVE_LOANS",
                f"The member still has {active_loans} active loan(s) and cannot be closed.",
            )
        self.status = target


class ContactChangeStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


@dataclass
class ContactChangeRequest:
    """A member's proposed contact change; nothing changes until a librarian approves (R12)."""

    id: UUID
    member_id: UUID
    proposed: ContactChanges
    previous: ContactChanges
    requested_at: datetime
    status: ContactChangeStatus = ContactChangeStatus.PENDING
    decided_by: UUID | None = None
    decided_at: datetime | None = None
    decision_reason: str | None = None

    @classmethod
    def submit(
        cls, *, id: UUID, member: Member, changes: ContactChanges, now: datetime
    ) -> ContactChangeRequest:
        """Keep only fields that differ from the member's current values, with those values."""
        proposed: dict[str, Any] = {}
        previous: dict[str, Any] = {}
        for name, _ in changes.pairs():
            new = getattr(changes, name)
            current = getattr(member, name)
            if new != current:
                proposed[name] = new
                previous[name] = current
        if not proposed:
            raise RuleViolation("NO_CHANGES", "The request does not change any contact detail.")
        return cls(
            id=id,
            member_id=member.id,
            proposed=ContactChanges(**proposed),
            previous=ContactChanges(**previous),
            requested_at=now,
        )

    def approve(self, decided_by: UUID, now: datetime) -> ContactChanges:
        """Mark approved and return the changes the caller must apply to the member."""
        self._ensure_pending()
        self.status = ContactChangeStatus.APPROVED
        self.decided_by = decided_by
        self.decided_at = now
        return self.proposed

    def reject(self, decided_by: UUID, now: datetime, reason: str) -> None:
        self._ensure_pending()
        if not reason.strip():
            raise RuleViolation("VALIDATION_ERROR", "A reason is required to reject a request.")
        self.status = ContactChangeStatus.REJECTED
        self.decided_by = decided_by
        self.decided_at = now
        self.decision_reason = reason

    def cancel(self, now: datetime) -> None:
        self._ensure_pending()
        self.status = ContactChangeStatus.CANCELLED
        self.decided_at = now

    def _ensure_pending(self) -> None:
        if self.status is not ContactChangeStatus.PENDING:
            raise RuleViolation(
                "CONTACT_CHANGE_NOT_PENDING", f"The request is already {self.status}."
            )


# --------------------------------------------------------------------------- #
# Loans
# --------------------------------------------------------------------------- #


class LoanStatus(StrEnum):
    ACTIVE = "ACTIVE"
    RETURNED = "RETURNED"


class LoanVersionKind(StrEnum):
    ISSUE = "ISSUE"
    RENEWAL = "RENEWAL"


@dataclass(frozen=True)
class LoanVersion:
    """One append-only entry in a loan's due-date history."""

    id: UUID
    loan_id: UUID
    version_no: int
    kind: LoanVersionKind
    due_date: date
    created_at: datetime
    performed_by: UUID


@dataclass
class Loan:
    """One borrowing of one copy. Aggregate root; each renewal appends a ``LoanVersion``.

    ``due_date`` and ``current_version`` mirror the latest version. Overdue is derived.
    """

    id: UUID
    member_id: UUID
    copy_id: UUID
    book_id: UUID
    issued_at: datetime
    due_date: date
    current_version: int
    versions: list[LoanVersion]
    returned_at: datetime | None = None

    @classmethod
    def issue(
        cls,
        *,
        id: UUID,
        member_id: UUID,
        copy_id: UUID,
        book_id: UUID,
        issued_at: datetime,
        today: date,
        performed_by: UUID,
        policy: LoanPolicy,
        version_id: UUID,
    ) -> Loan:
        due_date = policy.due_date_from(today)
        first = LoanVersion(
            id=version_id,
            loan_id=id,
            version_no=1,
            kind=LoanVersionKind.ISSUE,
            due_date=due_date,
            created_at=issued_at,
            performed_by=performed_by,
        )
        return cls(
            id=id,
            member_id=member_id,
            copy_id=copy_id,
            book_id=book_id,
            issued_at=issued_at,
            due_date=due_date,
            current_version=1,
            versions=[first],
        )

    def renew_blocker(self, today: date, policy: LoanPolicy, has_waiting: bool) -> str | None:
        """The error code of the first rule that forbids renewal, or ``None`` (R7).

        Priority: not active, overdue, renewal limit, waiting reservation.
        """
        if self.returned_at is not None:
            return "LOAN_NOT_ACTIVE"
        if today > self.due_date:
            return "LOAN_OVERDUE"
        if self.current_version - 1 >= policy.max_renewals:
            return "RENEWAL_LIMIT_REACHED"
        if has_waiting:
            return "BOOK_HAS_WAITING_RESERVATIONS"
        return None

    def renew(
        self,
        *,
        today: date,
        performed_by: UUID,
        created_at: datetime,
        policy: LoanPolicy,
        has_waiting: bool,
        version_id: UUID,
    ) -> LoanVersion:
        """Append a ``RENEWAL`` version due one loan period after ``today`` (not old due date)."""
        blocker = self.renew_blocker(today, policy, has_waiting)
        if blocker is not None:
            raise RuleViolation(blocker, _RENEW_MESSAGES[blocker])
        version = LoanVersion(
            id=version_id,
            loan_id=self.id,
            version_no=self.current_version + 1,
            kind=LoanVersionKind.RENEWAL,
            due_date=policy.due_date_from(today),
            created_at=created_at,
            performed_by=performed_by,
        )
        self.versions.append(version)
        self.current_version = version.version_no
        self.due_date = version.due_date
        return version

    def close(self, returned_at: datetime) -> None:
        if self.returned_at is not None:
            raise RuleViolation("LOAN_NOT_ACTIVE", "The loan has already been returned.")
        self.returned_at = returned_at

    def is_overdue(self, today: date) -> bool:
        return self.returned_at is None and self.due_date < today


_RENEW_MESSAGES = {
    "LOAN_NOT_ACTIVE": "The loan has already been returned.",
    "LOAN_OVERDUE": "An overdue loan cannot be renewed.",
    "RENEWAL_LIMIT_REACHED": "The loan has reached its renewal limit.",
    "BOOK_HAS_WAITING_RESERVATIONS": "Another member is waiting for this book.",
}


# --------------------------------------------------------------------------- #
# Reservations
# --------------------------------------------------------------------------- #


class ReservationStatus(StrEnum):
    WAITING = "WAITING"
    READY = "READY"
    FULFILLED = "FULFILLED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


@dataclass
class Reservation:
    id: UUID
    member_id: UUID
    book_id: UUID
    reserved_at: datetime
    status: ReservationStatus = ReservationStatus.WAITING
    copy_id: UUID | None = None
    ready_at: datetime | None = None
    pickup_deadline: datetime | None = None

    def mark_ready(self, copy_id: UUID, now: datetime, policy: LoanPolicy) -> None:
        """``WAITING`` -> ``READY``: a copy is held, pickup deadline = now + pickup window."""
        self._require(ReservationStatus.WAITING, ReservationStatus.READY)
        self.status = ReservationStatus.READY
        self.copy_id = copy_id
        self.ready_at = now
        self.pickup_deadline = policy.pickup_deadline_from(now)

    def fulfil(self) -> None:
        """``READY`` -> ``FULFILLED``: the copy was issued to the member."""
        self._require(ReservationStatus.READY, ReservationStatus.FULFILLED)
        self.status = ReservationStatus.FULFILLED

    def cancel(self) -> None:
        if self.status not in (ReservationStatus.WAITING, ReservationStatus.READY):
            raise RuleViolation(
                "RESERVATION_NOT_OPEN", f"The reservation is {self.status} and cannot be cancelled."
            )
        self.status = ReservationStatus.CANCELLED

    def expire(self, now: datetime) -> None:
        """``READY`` -> ``EXPIRED`` once the pickup deadline has been reached."""
        self._require(ReservationStatus.READY, ReservationStatus.EXPIRED)
        if self.pickup_deadline is not None and now < self.pickup_deadline:
            raise RuleViolation(
                "INVALID_STATUS_TRANSITION", "The pickup deadline has not passed yet."
            )
        self.status = ReservationStatus.EXPIRED

    def _require(self, expected: ReservationStatus, target: ReservationStatus) -> None:
        if self.status is not expected:
            raise RuleViolation(
                "INVALID_STATUS_TRANSITION",
                f"A reservation cannot change from {self.status} to {target}.",
            )
