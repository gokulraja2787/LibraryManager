"""Member-module repository interfaces (04-interfaces section 4)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from library_manager.domains.member import ContactChangeRequest, Loan, Member, Reservation


class MemberRepository(Protocol):
    def get(self, member_id: UUID) -> Member: ...

    def get_for_update(self, member_id: UUID) -> Member: ...

    def get_by_user_id(self, user_id: UUID) -> Member: ...

    def add(self, member: Member) -> None: ...

    def next_membership_no(self) -> str: ...


class ContactChangeRepository(Protocol):
    def get(self, request_id: UUID) -> ContactChangeRequest: ...

    def get_for_update(self, request_id: UUID) -> ContactChangeRequest: ...

    def find_pending_for_member(self, member_id: UUID) -> ContactChangeRequest | None: ...

    def add(self, request: ContactChangeRequest) -> None: ...


class LoanRepository(Protocol):
    def get(self, loan_id: UUID) -> Loan: ...  # includes versions

    def get_for_update(self, loan_id: UUID) -> Loan: ...

    def find_active_by_copy(self, copy_id: UUID) -> Loan | None: ...

    def count_active(self, member_id: UUID) -> int: ...

    def has_overdue(self, member_id: UUID, today: date) -> bool: ...

    def has_active_loan_of_book(self, member_id: UUID, book_id: UUID) -> bool: ...

    def list_overdue(self, today: date) -> Sequence[Loan]: ...  # used by reminder job

    def add(self, loan: Loan) -> None: ...  # versions inserted with it; never updated


class ReservationRepository(Protocol):
    def get_for_update(self, reservation_id: UUID) -> Reservation: ...

    def find_open(self, member_id: UUID, book_id: UUID) -> Reservation | None: ...

    def find_ready_for(self, member_id: UUID, copy_id: UUID) -> Reservation | None: ...

    def next_waiting_for_update(self, book_id: UUID) -> Reservation | None: ...  # oldest WAITING

    def has_waiting(self, book_id: UUID) -> bool: ...

    def has_open_for_book(self, book_id: UUID) -> bool: ...  # WAITING or READY

    def list_ready_expired(self, now: datetime) -> Sequence[Reservation]: ...

    def add(self, reservation: Reservation) -> None: ...
