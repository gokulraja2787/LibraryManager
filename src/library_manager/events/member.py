"""Domain event types (v1).

Only the member module publishes events; inventory is reserved (04-interfaces section 3).
Each event carries just the ids the handlers need.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from library_manager.events.base import DomainEvent


@dataclass(frozen=True)
class LoanIssued(DomainEvent):
    loan_id: UUID
    member_id: UUID
    book_id: UUID


@dataclass(frozen=True)
class LoanReturned(DomainEvent):
    loan_id: UUID
    member_id: UUID
    returned_late: bool


@dataclass(frozen=True)
class LoanRenewed(DomainEvent):
    loan_id: UUID
    version_no: int
    due_date: date


@dataclass(frozen=True)
class ReservationReady(DomainEvent):
    reservation_id: UUID
    member_id: UUID
    pickup_deadline: datetime


@dataclass(frozen=True)
class ReservationExpired(DomainEvent):
    reservation_id: UUID


@dataclass(frozen=True)
class ContactChangeDecided(DomainEvent):
    request_id: UUID
    member_id: UUID
    approved: bool


@dataclass(frozen=True)
class NotificationFailed(DomainEvent):
    """A mocked email could not be sent (R14). Logged at ERROR; librarians alerted."""

    notification_id: UUID
    error: str
