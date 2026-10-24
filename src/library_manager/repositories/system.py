"""System repository interfaces (04-interfaces section 4)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from library_manager.domains.system import (
    JobRun,
    JobStatus,
    NotificationLogEntry,
    NotificationStatus,
)


class NotificationLogRepository(Protocol):
    def get(self, notification_id: UUID) -> NotificationLogEntry: ...

    def try_claim(
        self, entry: NotificationLogEntry
    ) -> bool: ...  # INSERT ... ON CONFLICT DO NOTHING

    def mark(self, dedupe_key: str, status: NotificationStatus, at: datetime) -> None: ...

    def find_by_dedupe_key(self, dedupe_key: str) -> NotificationLogEntry | None: ...


class JobRunRepository(Protocol):
    def try_start(
        self, job_name: str, run_date: date, at: datetime
    ) -> JobRun | None: ...  # None = already ran

    def finish(
        self, run: JobRun, status: JobStatus, stats: Mapping[str, int], at: datetime
    ) -> None: ...
