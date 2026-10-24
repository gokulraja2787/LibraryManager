"""Internal query-parameter DTOs (the filter part of the ``...Query`` API models).

``limit``/``offset`` are passed separately as ``PageRequest`` to the services.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from library_manager.domains.member import LoanStatus, MemberStatus, ReservationStatus


@dataclass(frozen=True)
class BookQuery:
    q: str | None = None
    available_only: bool = False
    include_archived: bool = False


@dataclass(frozen=True)
class MemberQuery:
    q: str | None = None
    status: MemberStatus | None = None
    has_overdue: bool | None = None


@dataclass(frozen=True)
class ContactChangeQuery:
    status: str | None = None
    member_id: UUID | None = None


@dataclass(frozen=True)
class LoanQuery:
    member_id: UUID | None = None
    book_id: UUID | None = None
    status: LoanStatus | None = None
    overdue: bool | None = None
    due_on_or_before: date | None = None


@dataclass(frozen=True)
class ReservationQuery:
    member_id: UUID | None = None
    book_id: UUID | None = None
    status: ReservationStatus | None = None
