"""System service interfaces: jobs and librarian queries (04-interfaces section 7)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Protocol

from library_manager.dto.app.system import (
    DuesReportView,
    JobRunView,
    NotificationFailureAlertView,
    NotificationQuery,
    NotificationView,
)
from library_manager.dto.common import Actor, Page, PageRequest


class Job(Protocol):
    name: str

    def run(self, run_date: date) -> Mapping[str, int]: ...  # returns stats


class JobRunner(Protocol):
    def run(self, job_name: str, run_date: date | None = None) -> JobRunView: ...


class SystemQueryService(Protocol):  # librarian only
    def dues_report(self, actor: Actor, report_date: date) -> DuesReportView: ...

    def list_notifications(
        self, actor: Actor, query: NotificationQuery, page: PageRequest
    ) -> Page[NotificationView]: ...

    def notification_failures(self, actor: Actor) -> NotificationFailureAlertView: ...

    def list_job_runs(
        self, actor: Actor, job_name: str | None, page: PageRequest
    ) -> Page[JobRunView]: ...
