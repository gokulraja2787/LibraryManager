"""API shared types: scalars, enums, embedded refs, and the RFC 9457 problem body.

These Pydantic models mirror ``openapi.yaml``. The drift test
(``tests/unit/dto/test_openapi_models.py``) keeps them in sync.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

# --- scalars ---------------------------------------------------------------


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Role(StrEnum):
    LIBRARIAN = "librarian"
    MEMBER = "member"


class CopyStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    ON_LOAN = "ON_LOAN"
    ON_HOLD_SHELF = "ON_HOLD_SHELF"
    LOST = "LOST"
    WITHDRAWN = "WITHDRAWN"


class CopyStatusTarget(StrEnum):
    WITHDRAWN = "WITHDRAWN"
    LOST = "LOST"
    AVAILABLE = "AVAILABLE"


class MemberStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    CLOSED = "CLOSED"


class LoanStatus(StrEnum):
    ACTIVE = "ACTIVE"
    RETURNED = "RETURNED"


class LoanVersionKind(StrEnum):
    ISSUE = "ISSUE"
    RENEWAL = "RENEWAL"


class ReservationStatus(StrEnum):
    WAITING = "WAITING"
    READY = "READY"
    FULFILLED = "FULFILLED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class ContactChangeStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class ContactField(StrEnum):
    EMAIL = "email"
    PHONE = "phone"
    ADDRESS = "address"


class NotificationKind(StrEnum):
    OVERDUE_REMINDER = "OVERDUE_REMINDER"
    DUES_REPORT = "DUES_REPORT"
    RESERVATION_READY = "RESERVATION_READY"
    CONTACT_CHANGE_DECIDED = "CONTACT_CHANGE_DECIDED"


class NotificationStatus(StrEnum):
    SENT = "SENT"
    FAILED = "FAILED"


class JobName(StrEnum):
    OVERDUE_REMINDERS = "overdue_reminders"
    DAILY_DUES_REPORT = "daily_dues_report"
    EXPIRE_RESERVATIONS = "expire_reservations"
    PURGE_SESSIONS = "purge_sessions"


class JobStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class RemovalOutcome(StrEnum):
    DELETED = "DELETED"
    ARCHIVED = "ARCHIVED"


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


class ErrorCode(StrEnum):
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    SESSION_REVOKED = "SESSION_REVOKED"
    TOKEN_INVALID = "TOKEN_INVALID"
    FORBIDDEN = "FORBIDDEN"
    ACCOUNT_INACTIVE = "ACCOUNT_INACTIVE"
    NOT_FOUND = "NOT_FOUND"
    VERSION_CONFLICT = "VERSION_CONFLICT"
    ISBN_EXISTS = "ISBN_EXISTS"
    BARCODE_EXISTS = "BARCODE_EXISTS"
    EMAIL_EXISTS = "EMAIL_EXISTS"
    CURRENT_PASSWORD_INCORRECT = "CURRENT_PASSWORD_INCORRECT"
    MEMBER_NOT_ACTIVE = "MEMBER_NOT_ACTIVE"
    LOAN_LIMIT_REACHED = "LOAN_LIMIT_REACHED"
    MEMBER_HAS_OVERDUE = "MEMBER_HAS_OVERDUE"
    COPY_NOT_AVAILABLE = "COPY_NOT_AVAILABLE"
    COPY_RESERVED_FOR_OTHER = "COPY_RESERVED_FOR_OTHER"
    LOAN_OVERDUE = "LOAN_OVERDUE"
    RENEWAL_LIMIT_REACHED = "RENEWAL_LIMIT_REACHED"
    BOOK_HAS_WAITING_RESERVATIONS = "BOOK_HAS_WAITING_RESERVATIONS"
    LOAN_NOT_ACTIVE = "LOAN_NOT_ACTIVE"
    COPIES_AVAILABLE = "COPIES_AVAILABLE"
    DUPLICATE_RESERVATION = "DUPLICATE_RESERVATION"
    ALREADY_BORROWED = "ALREADY_BORROWED"
    BOOK_ARCHIVED = "BOOK_ARCHIVED"
    RESERVATION_NOT_OPEN = "RESERVATION_NOT_OPEN"
    COPY_NOT_WITHDRAWABLE = "COPY_NOT_WITHDRAWABLE"
    INVALID_STATUS_TRANSITION = "INVALID_STATUS_TRANSITION"
    MEMBER_HAS_ACTIVE_LOANS = "MEMBER_HAS_ACTIVE_LOANS"
    BOOK_IN_USE = "BOOK_IN_USE"
    CONTACT_CHANGE_PENDING = "CONTACT_CHANGE_PENDING"
    CONTACT_CHANGE_NOT_PENDING = "CONTACT_CHANGE_NOT_PENDING"
    NO_CHANGES = "NO_CHANGES"
    NOTIFICATION_NOT_FAILED = "NOTIFICATION_NOT_FAILED"
    VALIDATION_ERROR = "VALIDATION_ERROR"


# --- problem ---------------------------------------------------------------


class FieldError(ApiModel):
    field: str
    message: str


class Problem(ApiModel):
    type: str
    title: str
    status: int = Field(ge=400, le=599)
    detail: str
    code: ErrorCode
    errors: list[FieldError] | None = None


# --- pages -----------------------------------------------------------------


class PageMeta(ApiModel):
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)


def page_of[T](model: type[T]) -> type[ApiModel]:
    """Build a ``...Page`` model wrapping ``PageMeta`` + ``items: list[T]``."""

    class _Page(PageMeta):
        items: list[T]

    _Page.__name__ = f"{model.__name__}Page"
    _Page.__qualname__ = f"{model.__name__}Page"
    return _Page


# --- embedded references ----------------------------------------------------


class BookRef(ApiModel):
    id: UUID
    isbn: Annotated[str, Field(pattern=r"^[0-9]{13}$")]
    title: str
    author: str


class CopyRef(ApiModel):
    id: UUID
    barcode: Annotated[str, Field(pattern=r"^[A-Z0-9-]{4,32}$")]


class MemberRef(ApiModel):
    id: UUID
    membership_no: Annotated[str, Field(pattern=r"^M-[0-9]{6}$")]
    full_name: str


class UserRef(ApiModel):
    id: UUID
    email: str
    role: Role
