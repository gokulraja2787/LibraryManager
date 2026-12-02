"""Catalogue service implementation (04-interfaces section 7, plan section 4.12).

Write-side use cases for the catalogue: books and copies. Librarian only (R10);
removal honours R8 (archive when lent, hard delete only when never lent,
refused while in use); withdrawal honours R9 through ``BookCopy.change_status``.
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from library_manager.domains.authz import require_librarian
from library_manager.domains.common import Barcode, Conflict, Isbn, RuleViolation
from library_manager.domains.inventory import Book, BookCopy, CopyStatus
from library_manager.dto.app.inventory import (
    BookCreateCommand,
    BookUpdateCommand,
    CopyCreateCommand,
    CopyStatusCommand,
    RemovalOutcome,
    RemovalResult,
)
from library_manager.dto.common import Actor
from library_manager.repositories.uow import InventoryUoW
from library_manager.service.common import Clock, IdGenerator
from library_manager.service.inventory import CatalogueService


class CatalogueServiceImpl(CatalogueService):
    """Catalogue write side. Each method opens one UoW and commits it.

    Authorisation runs before the UoW opens (R10). On any failure the UoW
    context manager rolls back, so a refused write leaves the store untouched
    (plan 4.12: each write is atomic).
    """

    def __init__(
        self,
        uow_factory: Callable[[], InventoryUoW],
        clock: Clock,
        ids: IdGenerator,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._ids = ids

    # --- books --------------------------------------------------------------

    def add_book(self, actor: Actor, cmd: BookCreateCommand) -> UUID:
        require_librarian(actor)
        isbn = Isbn(cmd.isbn)  # RuleViolation(VALIDATION_ERROR) for bad input

        with self._uow_factory() as uow:
            if uow.books.find_by_isbn(isbn) is not None:
                raise Conflict("ISBN_EXISTS", f"A book with ISBN {isbn.value} already exists.")

            book = Book(
                id=self._ids.new_id(),
                isbn=isbn,
                title=cmd.title,
                author=cmd.author,
                publisher=cmd.publisher,
                published_year=cmd.published_year,
            )
            uow.books.add(book)
            for _ in range(cmd.initial_copies):
                copy = BookCopy(
                    id=self._ids.new_id(),
                    book_id=book.id,
                    barcode=uow.copies.next_barcode(),
                    acquired_on=self._clock.today(),
                )
                uow.copies.add(copy)
            uow.commit()
        return book.id

    def update_book(self, actor: Actor, book_id: UUID, cmd: BookUpdateCommand) -> None:
        require_librarian(actor)
        with self._uow_factory() as uow:
            book = uow.books.get(book_id)
            if cmd.version != book.version:
                raise Conflict(
                    "VERSION_CONFLICT",
                    f"Stale update: expected version {cmd.version}, "
                    f"the book is at version {book.version}.",
                )
            if cmd.isbn is not None:
                new_isbn = Isbn(cmd.isbn)
                existing = uow.books.find_by_isbn(new_isbn)
                if existing is not None and existing.id != book.id:
                    raise Conflict(
                        "ISBN_EXISTS", f"A book with ISBN {new_isbn.value} already exists."
                    )
                book.isbn = new_isbn
            if cmd.title is not None:
                book.title = cmd.title
            if cmd.author is not None:
                book.author = cmd.author
            if cmd.publisher is not None:
                book.publisher = cmd.publisher
            if cmd.published_year is not None:
                book.published_year = cmd.published_year
            book.version += 1
            uow.commit()

    def remove_book(self, actor: Actor, book_id: UUID) -> RemovalResult:
        require_librarian(actor)
        with self._uow_factory() as uow:
            book = uow.books.get(book_id)

            # R8: removal is refused while any copy is in circulation or any
            # reservation is open. A READY reservation always holds its copy on
            # the shelf, so the copy-status check covers it.
            for copy in uow.copies.list_for_book(book_id):
                if copy.status in (CopyStatus.ON_LOAN, CopyStatus.ON_HOLD_SHELF):
                    raise RuleViolation(
                        "BOOK_IN_USE",
                        f"A copy of this book is {copy.status} and it cannot be removed.",
                    )
            if uow.reservations.has_open_for_book(book_id):
                raise RuleViolation(
                    "BOOK_IN_USE", "This book has an open reservation and cannot be removed."
                )

            if uow.books.has_loan_history(book_id):
                # R8: a book that has been lent is archived, never hard-deleted.
                book.archive()
                outcome = RemovalOutcome.ARCHIVED
            else:
                for copy in uow.copies.list_for_book(book_id):
                    uow.copies.delete(copy)
                uow.books.delete(book)
                outcome = RemovalOutcome.DELETED
            uow.commit()
        return RemovalResult(outcome=outcome)

    # --- copies -------------------------------------------------------------

    def add_copy(self, actor: Actor, book_id: UUID, cmd: CopyCreateCommand) -> UUID:
        require_librarian(actor)
        with self._uow_factory() as uow:
            book = uow.books.get(book_id)
            if book.is_archived:
                raise RuleViolation("BOOK_ARCHIVED", "An archived book cannot get new copies.")

            if cmd.barcode is not None:
                barcode = Barcode(cmd.barcode)  # RuleViolation(VALIDATION_ERROR) if bad
            else:
                barcode = uow.copies.next_barcode()
            if uow.copies.find_by_barcode(barcode) is not None:
                raise Conflict("BARCODE_EXISTS", f"A copy with barcode {barcode.value} exists.")

            copy = BookCopy(
                id=self._ids.new_id(),
                book_id=book.id,
                barcode=barcode,
                acquired_on=cmd.acquired_on or self._clock.today(),
            )
            uow.copies.add(copy)
            uow.commit()
        return copy.id

    def change_copy_status(self, actor: Actor, copy_id: UUID, cmd: CopyStatusCommand) -> None:
        require_librarian(actor)
        with self._uow_factory() as uow:
            copy = uow.copies.get(copy_id)
            # R9 and the copy state diagram live on the entity; ON_LOAN and
            # ON_HOLD_SHELF are circulation states and cannot be set here.
            copy.change_status(cmd.status)
            uow.commit()
