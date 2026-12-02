"""Inventory entities: ``Book`` (title level) and ``BookCopy`` (physical item).

State changes live on the entity so every rule is in one place (04-interfaces
section 5). All violations are ``RuleViolation``; the API maps them to HTTP by code.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from uuid import UUID

from library_manager.domains.common import Barcode, Isbn, RuleViolation


class CopyStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    ON_LOAN = "ON_LOAN"
    ON_HOLD_SHELF = "ON_HOLD_SHELF"
    LOST = "LOST"
    WITHDRAWN = "WITHDRAWN"


@dataclass
class Book:
    id: UUID
    isbn: Isbn
    title: str
    author: str
    version: int = 1
    publisher: str | None = None
    published_year: int | None = None
    is_archived: bool = False

    def archive(self) -> None:
        """Hide the book from the catalogue. Idempotent."""
        self.is_archived = True


@dataclass
class BookCopy:
    id: UUID
    book_id: UUID
    barcode: Barcode
    acquired_on: date
    status: CopyStatus = CopyStatus.AVAILABLE

    def mark_on_loan(self) -> None:
        """Issue: ``AVAILABLE`` or ``ON_HOLD_SHELF`` -> ``ON_LOAN``."""
        self._move(CopyStatus.ON_LOAN, {CopyStatus.AVAILABLE, CopyStatus.ON_HOLD_SHELF})

    def mark_returned(self, hold: bool) -> None:
        """Return: ``ON_LOAN`` -> ``ON_HOLD_SHELF`` if a reservation waits, else ``AVAILABLE``."""
        target = CopyStatus.ON_HOLD_SHELF if hold else CopyStatus.AVAILABLE
        self._move(target, {CopyStatus.ON_LOAN})

    def release_hold(self) -> None:
        """Reservation ended with an empty queue: ``ON_HOLD_SHELF`` -> ``AVAILABLE``."""
        self._move(CopyStatus.AVAILABLE, {CopyStatus.ON_HOLD_SHELF})

    def change_status(self, target: CopyStatus) -> None:
        """Librarian-driven change: withdraw (R9), mark lost, or mark found.

        ``ON_LOAN`` and ``ON_HOLD_SHELF`` are circulation states and can only be
        reached through ``mark_on_loan`` / ``mark_returned``.
        """
        if target is CopyStatus.WITHDRAWN:
            if self.status is not CopyStatus.AVAILABLE:
                raise RuleViolation(
                    "COPY_NOT_WITHDRAWABLE",
                    f"Only an available copy can be withdrawn (copy is {self.status}).",
                )
            self.status = target
        elif target is CopyStatus.LOST:
            self._move(target, {CopyStatus.ON_LOAN})
        elif target is CopyStatus.AVAILABLE:
            self._move(target, {CopyStatus.LOST})
        else:
            raise _invalid_transition(self.status, target)

    def _move(self, target: CopyStatus, allowed_from: set[CopyStatus]) -> None:
        if self.status not in allowed_from:
            raise _invalid_transition(self.status, target)
        self.status = target


def _invalid_transition(current: CopyStatus, target: CopyStatus) -> RuleViolation:
    return RuleViolation(
        "INVALID_STATUS_TRANSITION", f"A copy cannot change from {current} to {target}."
    )
