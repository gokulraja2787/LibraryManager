"""Member service interfaces (04-interfaces section 7).

Member-scoped query methods force ``member_id = actor.member_id`` for members,
so a member can never list someone else's data (R11).
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol
from uuid import UUID

from library_manager.dto.app.member import (
    ContactChangeCommand,
    ContactChangeView,
    ContactUpdateCommand,
    EnrolCommand,
    LoanDetailView,
    LoanHistoryItemView,
    LoanView,
    MemberDashboardView,
    MemberStatusCommand,
    MemberSummaryView,
    MemberView,
    ReservationView,
    ReturnOutcome,
)
from library_manager.dto.app.queries import (
    ContactChangeQuery,
    LoanQuery,
    MemberQuery,
    ReservationQuery,
)
from library_manager.dto.common import Actor, Page, PageRequest


class MemberService(Protocol):
    def enrol(self, actor: Actor, cmd: EnrolCommand) -> UUID: ...  # librarian only (R10)

    def update_contact(self, actor: Actor, member_id: UUID, cmd: ContactUpdateCommand) -> None: ...

    def change_status(self, actor: Actor, member_id: UUID, cmd: MemberStatusCommand) -> None: ...


class ContactChangeService(Protocol):  # four-eyes (R12); no name changes (R12a)
    def submit(self, actor: Actor, cmd: ContactChangeCommand) -> UUID: ...  # member, own

    def cancel(self, actor: Actor, request_id: UUID) -> None: ...  # member, own, PENDING

    def approve(self, actor: Actor, request_id: UUID, reason: str | None) -> None: ...  # librarian

    def reject(self, actor: Actor, request_id: UUID, reason: str) -> None: ...  # librarian


class CirculationService(Protocol):
    def issue(self, actor: Actor, member_id: UUID, barcode: str) -> UUID: ...  # librarian; R2-R4

    def return_copy(self, actor: Actor, barcode: str) -> ReturnOutcome: ...  # librarian; R6

    def renew(
        self, actor: Actor, loan_id: UUID, expected_version: int
    ) -> None: ...  # own or librarian; R7


class ReservationService(Protocol):
    def reserve(self, actor: Actor, book_id: UUID, member_id: UUID | None = None) -> UUID: ...  # R5

    def cancel(self, actor: Actor, reservation_id: UUID) -> None: ...  # own or librarian

    def expire_overdue_pickups(self, now: datetime) -> int: ...  # job


class MemberQueryService(Protocol):
    def list_members(
        self, actor: Actor, query: MemberQuery, page: PageRequest
    ) -> Page[MemberSummaryView]: ...

    def get_member(self, actor: Actor, member_id: UUID) -> MemberView: ...

    def list_contact_changes(
        self, actor: Actor, query: ContactChangeQuery, page: PageRequest
    ) -> Page[ContactChangeView]: ...

    def list_loans(self, actor: Actor, query: LoanQuery, page: PageRequest) -> Page[LoanView]: ...

    def get_loan(self, actor: Actor, loan_id: UUID) -> LoanDetailView: ...

    def list_reservations(
        self, actor: Actor, query: ReservationQuery, page: PageRequest
    ) -> Page[ReservationView]: ...


class DashboardService(Protocol):
    def for_member(self, actor: Actor, member_id: UUID) -> MemberDashboardView: ...

    def history(
        self, actor: Actor, member_id: UUID, page: PageRequest
    ) -> Page[LoanHistoryItemView]: ...
