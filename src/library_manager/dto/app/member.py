"""Application DTOs for the member module: commands in, views out (no Pydantic)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from library_manager.domains.inventory import CopyStatus
from library_manager.domains.member import (
    ContactChangeStatus,
    LoanStatus,
    LoanVersionKind,
    MemberStatus,
    ReservationStatus,
)
from library_manager.dto.common import BookRef, CopyRef, MemberRef, UserRef

# --- blocked reasons (mirror the API enums; codes match 03-dtos section 11) -


class BorrowBlockedReason(StrEnum):
    MEMBER_NOT_ACTIVE = "MEMBER_NOT_ACTIVE"
    LOAN_LIMIT_REACHED = "LOAN_LIMIT_REACHED"
    MEMBER_HAS_OVERDUE = "MEMBER_HAS_OVERDUE"


class RenewBlockedReason(StrEnum):
    LOAN_NOT_ACTIVE = "LOAN_NOT_ACTIVE"
    MEMBER_NOT_ACTIVE = "MEMBER_NOT_ACTIVE"
    LOAN_OVERDUE = "LOAN_OVERDUE"
    MEMBER_HAS_OVERDUE = "MEMBER_HAS_OVERDUE"
    RENEWAL_LIMIT_REACHED = "RENEWAL_LIMIT_REACHED"
    BOOK_HAS_WAITING_RESERVATIONS = "BOOK_HAS_WAITING_RESERVATIONS"


# --- commands ---------------------------------------------------------------


@dataclass(frozen=True)
class EnrolCommand:
    full_name: str
    email: str
    initial_password: str
    phone: str | None = None
    address: str | None = None


@dataclass(frozen=True)
class ContactUpdateCommand:
    version: int
    email: str | None = None
    phone: str | None = None
    address: str | None = None


@dataclass(frozen=True)
class MemberStatusCommand:
    version: int
    status: MemberStatus
    reason: str | None = None


@dataclass(frozen=True)
class ContactChangeCommand:
    email: str | None = None
    phone: str | None = None
    address: str | None = None


@dataclass(frozen=True)
class ContactChangeDecisionCommand:
    reason: str | None = None


# --- views ------------------------------------------------------------------


@dataclass(frozen=True)
class MemberSummaryView:
    id: UUID
    membership_no: str
    full_name: str
    email: str
    status: MemberStatus
    active_loans: int
    has_overdue: bool


@dataclass(frozen=True)
class MemberView:
    id: UUID
    membership_no: str
    full_name: str
    email: str
    status: MemberStatus
    active_loans: int
    has_overdue: bool
    phone: str | None
    address: str | None
    enrolled_on: date
    version: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class FieldChangeView:
    field: str  # email | phone | address
    current_value: str | None
    proposed_value: str | None


@dataclass(frozen=True)
class ContactChangeView:
    id: UUID
    member: MemberRef
    status: ContactChangeStatus
    changes: tuple[FieldChangeView, ...]
    requested_at: datetime
    decided_by: UserRef | None = None
    decided_at: datetime | None = None
    decision_reason: str | None = None


@dataclass(frozen=True)
class LoanVersionView:
    version_no: int
    kind: LoanVersionKind
    due_date: date
    created_at: datetime
    performed_by: UserRef


@dataclass(frozen=True)
class LoanView:
    id: UUID
    member: MemberRef
    book: BookRef
    copy: CopyRef
    status: LoanStatus
    issued_at: datetime
    due_date: date
    returned_at: datetime | None
    current_version: int
    renewals_used: int
    renewals_remaining: int
    is_overdue: bool
    days_overdue: int
    can_renew: bool
    renew_blocked_reason: RenewBlockedReason | None = None


@dataclass(frozen=True)
class LoanDetailView(LoanView):
    versions: tuple[LoanVersionView, ...] = field(default=())


@dataclass(frozen=True)
class ReservationReadyView:
    reservation_id: UUID
    member: MemberRef
    pickup_deadline: datetime


@dataclass(frozen=True)
class ReturnOutcome:
    """Result of a return: the closed loan, where the copy went, and the hold, if any."""

    loan: LoanView
    copy_status: CopyStatus
    reservation_ready: ReservationReadyView | None = None


@dataclass(frozen=True)
class ReservationView:
    id: UUID
    book: BookRef
    member: MemberRef
    status: ReservationStatus
    reserved_at: datetime
    queue_position: int | None = None
    ready_at: datetime | None = None
    pickup_deadline: datetime | None = None
    copy: CopyRef | None = None


# --- dashboard --------------------------------------------------------------


@dataclass(frozen=True)
class BorrowingStatusView:
    active_loans: int
    max_active_loans: int
    overdue_loans: int
    can_borrow: bool
    borrow_blocked_reason: BorrowBlockedReason | None = None


@dataclass(frozen=True)
class DashboardLoanView:
    loan_id: UUID
    book: BookRef
    issued_at: datetime
    due_date: date
    days_until_due: int
    is_overdue: bool
    renewals_remaining: int
    can_renew: bool
    renew_blocked_reason: RenewBlockedReason | None = None


@dataclass(frozen=True)
class LoanHistoryItemView:
    loan_id: UUID
    book: BookRef
    issued_at: datetime
    returned_at: datetime
    final_due_date: date
    renewals_used: int
    returned_late: bool


@dataclass(frozen=True)
class MemberDashboardView:
    member: MemberSummaryView
    borrowing: BorrowingStatusView
    current_loans: tuple[DashboardLoanView, ...]
    reservations: tuple[ReservationView, ...]
    pending_contact_change: ContactChangeView | None = None
