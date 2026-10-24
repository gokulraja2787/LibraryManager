"""Application DTOs for the catalogue: commands in, views out (no Pydantic)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from library_manager.domains.inventory import CopyStatus
from library_manager.dto.common import BookRef, MemberRef


class RemovalOutcome(StrEnum):
    DELETED = "DELETED"
    ARCHIVED = "ARCHIVED"


@dataclass(frozen=True)
class RemovalResult:
    outcome: RemovalOutcome


# --- commands ---------------------------------------------------------------


@dataclass(frozen=True)
class BookCreateCommand:
    isbn: str
    title: str
    author: str
    publisher: str | None = None
    published_year: int | None = None
    initial_copies: int = 1


@dataclass(frozen=True)
class BookUpdateCommand:
    version: int
    isbn: str | None = None
    title: str | None = None
    author: str | None = None
    publisher: str | None = None
    published_year: int | None = None


@dataclass(frozen=True)
class CopyCreateCommand:
    barcode: str | None = None
    acquired_on: date | None = None


@dataclass(frozen=True)
class CopyStatusCommand:
    status: CopyStatus
    note: str | None = None


# --- views ------------------------------------------------------------------


@dataclass(frozen=True)
class BookSummaryView:
    id: UUID
    isbn: str
    title: str
    author: str
    total_copies: int
    available_copies: int
    is_archived: bool


@dataclass(frozen=True)
class BookView:
    id: UUID
    isbn: str
    title: str
    author: str
    total_copies: int
    available_copies: int
    is_archived: bool
    publisher: str | None
    published_year: int | None
    waiting_reservations: int
    version: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class CopyLoanInfoView:
    loan_id: UUID
    member: MemberRef
    due_date: date
    is_overdue: bool


@dataclass(frozen=True)
class CopyView:
    id: UUID
    book: BookRef
    barcode: str
    status: CopyStatus
    acquired_on: date
    current_loan: CopyLoanInfoView | None = None
    held_for: MemberRef | None = None
