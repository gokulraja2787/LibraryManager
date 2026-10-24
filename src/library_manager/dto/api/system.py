"""API models for the system (reports, notifications, jobs). Librarian only.

Mirror openapi.yaml.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from pydantic import Field

from library_manager.dto.api.common import (
    ApiModel,
    BookRef,
    CopyRef,
    JobName,
    JobStatus,
    MemberRef,
    NotificationKind,
    NotificationStatus,
    page_of,
)

Phone = Annotated[str, Field(pattern=r"^\+?[1-9][0-9]{6,14}$")]


class DueItem(ApiModel):
    loan_id: UUID
    member: MemberRef
    member_email: str
    member_phone: Phone | None
    book: BookRef
    copy: CopyRef  # type: ignore[assignment]  # spec-mandated field name; shadows BaseModel.copy
    due_date: date
    days_overdue: int = Field(ge=0)
    reminders_sent: int = Field(ge=0)


class DuesTotals(ApiModel):
    overdue_loans: int = Field(ge=0)
    overdue_members: int = Field(ge=0)
    due_today: int = Field(ge=0)


class DuesReport(ApiModel):
    report_date: date
    generated_at: datetime
    overdue: list[DueItem]
    due_today: list[DueItem]
    totals: DuesTotals


class NotificationRead(ApiModel):
    id: UUID
    kind: NotificationKind
    recipient_email: str
    subject: str
    body: str
    status: NotificationStatus
    error: str | None = None
    attempts: int = Field(ge=1)
    sent_at: datetime | None = None
    dedupe_key: str


class NotificationFailureAlert(ApiModel):
    open_failures: int = Field(ge=0)
    latest: list[NotificationRead] = Field(max_length=10)


class JobRunRequest(ApiModel):
    run_date: date | None = None


class JobRunRead(ApiModel):
    id: UUID
    job_name: JobName
    run_date: date
    status: JobStatus
    started_at: datetime
    finished_at: datetime | None = None
    stats: dict[str, int]


NotificationPage = page_of(NotificationRead)
JobRunPage = page_of(JobRunRead)
