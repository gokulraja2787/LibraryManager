"""Read-side query interfaces (04-interfaces section 9).

Implemented with SQLAlchemy Core; return view DTOs that map 1:1 to the API
responses. Joins across modules are allowed here because they are reads only.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Protocol
from uuid import UUID

from library_manager.dto.app.inventory import BookSummaryView, BookView, CopyView
from library_manager.dto.app.member import (
    ContactChangeView,
    LoanDetailView,
    LoanHistoryItemView,
    LoanView,
    MemberDashboardView,
    MemberSummaryView,
    MemberView,
    ReservationView,
)
from library_manager.dto.app.queries import (
    BookQuery,
    ContactChangeQuery,
    LoanQuery,
    MemberQuery,
    ReservationQuery,
)
from library_manager.dto.app.system import (
    DuesReportView,
    JobRunView,
    NotificationFailureAlertView,
    NotificationQuery,
    NotificationView,
    OverdueReminderView,
)
from library_manager.dto.common import Page, PageRequest


class CatalogueQueries(Protocol):
    def list_books(
        self, query: BookQuery, include_archived: bool, page: PageRequest
    ) -> Page[BookSummaryView]: ...

    def get_book(self, book_id: UUID) -> BookView: ...  # includes waiting_reservations

    def get_copy(self, copy_id: UUID) -> CopyView: ...  # current_loan, held_for


class MemberQueries(Protocol):
    def list_members(self, query: MemberQuery, page: PageRequest) -> Page[MemberSummaryView]: ...

    def get_member(self, member_id: UUID) -> MemberView: ...

    def list_contact_changes(
        self, query: ContactChangeQuery, page: PageRequest
    ) -> Page[ContactChangeView]: ...


class LoanQueries(Protocol):
    def list_loans(self, query: LoanQuery, today: date, page: PageRequest) -> Page[LoanView]: ...

    def get_loan(self, loan_id: UUID, today: date) -> LoanDetailView: ...

    def list_reservations(
        self, query: ReservationQuery, page: PageRequest
    ) -> Page[ReservationView]: ...


class DashboardQueries(Protocol):
    def dashboard(self, member_id: UUID, today: date) -> MemberDashboardView: ...

    def history(self, member_id: UUID, page: PageRequest) -> Page[LoanHistoryItemView]: ...


class DuesQueries(Protocol):
    def dues_report(self, report_date: date) -> DuesReportView: ...

    def overdue_reminders(self, today: date) -> Sequence[OverdueReminderView]: ...


class SystemQueries(Protocol):
    def list_notifications(
        self, query: NotificationQuery, page: PageRequest
    ) -> Page[NotificationView]: ...

    def list_job_runs(self, job_name: str | None, page: PageRequest) -> Page[JobRunView]: ...

    def notification_failures(self) -> NotificationFailureAlertView: ...
