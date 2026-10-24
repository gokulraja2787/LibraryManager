"""API models for the catalogue and copies (mirror openapi.yaml)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from pydantic import Field, model_validator

from library_manager.dto.api.common import (
    ApiModel,
    BookRef,
    CopyStatus,
    CopyStatusTarget,
    MemberRef,
    RemovalOutcome,
    page_of,
)

IsbnInput = Annotated[str, Field(pattern=r"^[0-9Xx -]{10,17}$")]
Isbn13 = Annotated[str, Field(pattern=r"^[0-9]{13}$")]
BarcodeOut = Annotated[str, Field(pattern=r"^[A-Z0-9-]{4,32}$")]
BarcodeInput = Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{4,32}$")]


class BookCreate(ApiModel):
    isbn: IsbnInput
    title: str = Field(min_length=1, max_length=300)
    author: str = Field(min_length=1, max_length=200)
    publisher: str | None = Field(default=None, max_length=200)
    published_year: int | None = Field(default=None, ge=1450)
    initial_copies: int = Field(default=1, ge=0, le=100)


class BookUpdate(ApiModel):
    version: int = Field(ge=1)
    isbn: IsbnInput | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    author: str | None = Field(default=None, min_length=1, max_length=200)
    publisher: str | None = Field(default=None, max_length=200)
    published_year: int | None = Field(default=None, ge=1450)

    @model_validator(mode="after")
    def _at_least_one_change(self) -> BookUpdate:
        # openapi: minProperties 2 (version + at least one field)
        if len(self.model_fields_set) < 2:
            raise ValueError("At least one field besides 'version' must be sent.")
        return self


class BookSummary(ApiModel):
    id: UUID
    isbn: Isbn13
    title: str
    author: str
    total_copies: int = Field(ge=0)
    available_copies: int = Field(ge=0)
    is_archived: bool


class BookRead(BookSummary):
    publisher: str | None
    published_year: int | None
    waiting_reservations: int = Field(ge=0)
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class RemovalResult(ApiModel):
    outcome: RemovalOutcome


class CopyCreate(ApiModel):
    barcode: BarcodeInput | None = None
    acquired_on: date | None = None  # defaults to today


class CopyStatusChange(ApiModel):
    status: CopyStatusTarget
    note: str | None = Field(default=None, max_length=500)


class CopyLoanInfo(ApiModel):
    loan_id: UUID
    member: MemberRef
    due_date: date
    is_overdue: bool


class CopyRead(ApiModel):
    id: UUID
    book: BookRef
    barcode: BarcodeOut
    status: CopyStatus
    acquired_on: date
    current_loan: CopyLoanInfo | None = None
    held_for: MemberRef | None = None


BookSummaryPage = page_of(BookSummary)
CopyPage = page_of(CopyRead)
