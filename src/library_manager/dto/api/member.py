"""API models for members, contact changes, circulation, reservations, dashboard.

Mirror openapi.yaml.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from pydantic import Field, model_validator

from library_manager.dto.api.common import (
    ApiModel,
    BookRef,
    BorrowBlockedReason,
    ContactChangeStatus,
    ContactField,
    CopyRef,
    LoanStatus,
    LoanVersionKind,
    MemberRef,
    MemberStatus,
    RenewBlockedReason,
    ReservationStatus,
    UserRef,
    page_of,
)

Phone = Annotated[str, Field(pattern=r"^\+?[1-9][0-9]{6,14}$")]
Password = Annotated[str, Field(min_length=12, max_length=128)]


# --- members ----------------------------------------------------------------


class MemberEnrol(ApiModel):
    full_name: str = Field(min_length=1, max_length=200)
    email: str
    phone: Phone | None = None
    address: str | None = Field(default=None, max_length=500)
    initial_password: Password


class MemberContactUpdate(ApiModel):
    version: int = Field(ge=1)
    email: str | None = None
    phone: Phone | None = None
    address: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _at_least_one_change(self) -> MemberContactUpdate:
        if len(self.model_fields_set) < 2:
            raise ValueError("At least one field besides 'version' must be sent.")
        return self


class MemberStatusChange(ApiModel):
    version: int = Field(ge=1)
    status: MemberStatus
    reason: str | None = Field(default=None, max_length=500)


class MemberSummary(ApiModel):
    id: UUID
    membership_no: str
    full_name: str
    email: str
    status: MemberStatus
    active_loans: int = Field(ge=0)
    has_overdue: bool


class MemberRead(MemberSummary):
    phone: Phone | None
    address: str | None
    enrolled_on: date
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


# --- contact changes --------------------------------------------------------


class ContactChangeCreate(ApiModel):
    email: str | None = None
    phone: Phone | None = None
    address: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _at_least_one_field(self) -> ContactChangeCreate:
        if not self.model_fields_set:
            raise ValueError("At least one contact field must be sent.")
        return self


class ContactChangeDecision(ApiModel):
    reason: str | None = Field(default=None, max_length=500)


class ContactChangeRejection(ApiModel):
    reason: str = Field(min_length=1, max_length=500)


class FieldChange(ApiModel):
    field: ContactField
    current_value: str | None
    proposed_value: str | None


class ContactChangeRead(ApiModel):
    id: UUID
    member: MemberRef
    status: ContactChangeStatus
    changes: list[FieldChange]
    requested_at: datetime
    decided_by: UserRef | None = None
    decided_at: datetime | None = None
    decision_reason: str | None = None


# --- circulation -----------------------------------------------------------


class LoanIssue(ApiModel):
    member_id: UUID
    copy_barcode: str


class LoanReturn(ApiModel):
    copy_barcode: str


class LoanRenew(ApiModel):
    expected_version: int = Field(ge=1)


class LoanRead(ApiModel):
    id: UUID
    member: MemberRef
    book: BookRef
    copy: CopyRef  # type: ignore[assignment]  # spec-mandated field name; shadows BaseModel.copy
    status: LoanStatus
    issued_at: datetime
    due_date: date
    returned_at: datetime | None
    current_version: int = Field(ge=1)
    renewals_used: int = Field(ge=0)
    renewals_remaining: int = Field(ge=0)
    is_overdue: bool
    days_overdue: int = Field(ge=0)
    can_renew: bool
    renew_blocked_reason: RenewBlockedReason | None


class LoanVersionRead(ApiModel):
    version_no: int = Field(ge=1)
    kind: LoanVersionKind
    due_date: date
    created_at: datetime
    performed_by: UserRef


class LoanDetail(LoanRead):
    versions: list[LoanVersionRead]


class ReservationReady(ApiModel):
    reservation_id: UUID
    member: MemberRef
    pickup_deadline: datetime


class ReturnResult(ApiModel):
    loan: LoanRead
    copy_status: str  # AVAILABLE | ON_HOLD_SHELF
    reservation_ready: ReservationReady | None = None


# --- reservations ----------------------------------------------------------


class ReservationCreate(ApiModel):
    book_id: UUID
    member_id: UUID | None = None


class ReservationRead(ApiModel):
    id: UUID
    book: BookRef
    member: MemberRef
    status: ReservationStatus
    reserved_at: datetime
    queue_position: int | None = Field(default=None, ge=1)
    ready_at: datetime | None = None
    pickup_deadline: datetime | None = None
    copy: CopyRef | None = None  # type: ignore[assignment]  # shadows BaseModel.copy


# --- dashboard -------------------------------------------------------------


class BorrowingStatus(ApiModel):
    active_loans: int = Field(ge=0)
    max_active_loans: int = Field(ge=1)
    overdue_loans: int = Field(ge=0)
    can_borrow: bool
    borrow_blocked_reason: BorrowBlockedReason | None


class DashboardLoan(ApiModel):
    loan_id: UUID
    book: BookRef
    issued_at: datetime
    due_date: date
    days_until_due: int
    is_overdue: bool
    renewals_remaining: int = Field(ge=0)
    can_renew: bool
    renew_blocked_reason: RenewBlockedReason | None


class LoanHistoryItem(ApiModel):
    loan_id: UUID
    book: BookRef
    issued_at: datetime
    returned_at: datetime
    final_due_date: date
    renewals_used: int = Field(ge=0)
    returned_late: bool


class MemberDashboard(ApiModel):
    member: MemberSummary
    borrowing: BorrowingStatus
    current_loans: list[DashboardLoan]
    reservations: list[ReservationRead]
    pending_contact_change: ContactChangeRead | None = None


# --- pages -----------------------------------------------------------------


MemberSummaryPage = page_of(MemberSummary)
ContactChangePage = page_of(ContactChangeRead)
LoanPage = page_of(LoanRead)
LoanHistoryPage = page_of(LoanHistoryItem)
ReservationPage = page_of(ReservationRead)
