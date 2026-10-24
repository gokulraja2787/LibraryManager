"""System entities: the notification outbox entry and the job-run audit row."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from library_manager.domains.common import Email, RuleViolation


class NotificationKind(StrEnum):
    OVERDUE_REMINDER = "OVERDUE_REMINDER"
    DUES_REPORT = "DUES_REPORT"
    RESERVATION_READY = "RESERVATION_READY"
    CONTACT_CHANGE_DECIDED = "CONTACT_CHANGE_DECIDED"


class NotificationStatus(StrEnum):
    SENT = "SENT"
    FAILED = "FAILED"


class JobStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


@dataclass
class NotificationLogEntry:
    """One outgoing (mocked) email. ``dedupe_key`` prevents duplicates (R14)."""

    id: UUID
    dedupe_key: str
    kind: NotificationKind
    recipient_user_id: UUID | None
    recipient_email: Email
    subject: str
    body: str
    context: Mapping[str, Any]
    status: NotificationStatus
    error: str | None = None
    attempts: int = 0
    sent_at: datetime | None = None

    def mark_sent(self, at: datetime) -> None:
        self.attempts += 1
        self.status = NotificationStatus.SENT
        self.sent_at = at
        self.error = None

    def mark_failed(self, error: str) -> None:
        self.attempts += 1
        self.status = NotificationStatus.FAILED
        self.error = error


@dataclass
class JobRun:
    id: UUID
    job_name: str
    run_date: date
    status: JobStatus
    started_at: datetime
    finished_at: datetime | None = None
    stats: Mapping[str, int] = field(default_factory=dict)

    def finish(self, status: JobStatus, stats: Mapping[str, int], at: datetime) -> None:
        if self.status is not JobStatus.RUNNING:
            raise RuleViolation(
                "INVALID_STATUS_TRANSITION",
                f"Only a running job can be finished (is {self.status}).",
            )
        self.status = status
        self.finished_at = at
        self.stats = dict(stats)
