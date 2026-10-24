"""Application DTOs for the system module: outbox items, jobs, dues report, queries."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from library_manager.domains.common import Email
from library_manager.domains.system import (
    JobStatus,
    NotificationKind,
    NotificationStatus,
)
from library_manager.dto.common import BookRef, CopyRef, MemberRef

# --- email (internal) -------------------------------------------------------


class SendResult(StrEnum):
    SENT = "SENT"
    DUPLICATE = "DUPLICATE"
    FAILED = "FAILED"


@dataclass(frozen=True)
class EmailMessage:
    to: Email
    subject: str
    body: str
    kind: NotificationKind
    dedupe_key: str
    context: Mapping[str, Any] = field(default_factory=dict)


# --- views ------------------------------------------------------------------


@dataclass(frozen=True)
class NotificationView:
    id: UUID
    kind: NotificationKind
    recipient_email: str
    subject: str
    body: str
    status: NotificationStatus
    error: str | None = None
    attempts: int = 0
    sent_at: datetime | None = None
    dedupe_key: str = ""


@dataclass(frozen=True)
class NotificationFailureAlertView:
    open_failures: int
    latest: tuple[NotificationView, ...] = ()


@dataclass(frozen=True)
class JobRunView:
    id: UUID
    job_name: str
    run_date: date
    status: JobStatus
    started_at: datetime
    finished_at: datetime | None = None
    stats: Mapping[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class DueItemView:
    loan_id: UUID
    member: MemberRef
    member_email: str
    member_phone: str | None
    book: BookRef
    copy: CopyRef
    due_date: date
    days_overdue: int
    reminders_sent: int


@dataclass(frozen=True)
class DuesTotalsView:
    overdue_loans: int
    overdue_members: int
    due_today: int


@dataclass(frozen=True)
class DuesReportView:
    report_date: date
    generated_at: datetime
    overdue: tuple[DueItemView, ...]
    due_today: tuple[DueItemView, ...]
    totals: DuesTotalsView


@dataclass(frozen=True)
class ContactChangeDecisionView:
    request_id: UUID
    member: MemberRef
    member_email: str
    member_phone: str | None
    approved: bool
    reason: str | None = None


@dataclass(frozen=True)
class OverdueReminderView:
    loan_id: UUID
    member: MemberRef
    member_email: str
    member_phone: str | None
    book: BookRef
    copy: CopyRef
    due_date: date
    days_overdue: int
    reminders_sent: int
    run_date: date


# --- query parameters (internal) -------------------------------------------


@dataclass(frozen=True)
class NotificationQuery:
    kind: NotificationKind | None = None
    status: NotificationStatus | None = None
    recipient_email: str | None = None
    sent_from: date | None = None
    sent_to: date | None = None


@dataclass(frozen=True)
class JobRunQuery:
    job_name: str | None = None
