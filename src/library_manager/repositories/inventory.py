"""Inventory repository interfaces (04-interfaces section 4)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from library_manager.domains.common import Barcode, Isbn
from library_manager.domains.inventory import Book, BookCopy


class BookRepository(Protocol):
    def get(self, book_id: UUID) -> Book: ...

    def find_by_isbn(self, isbn: Isbn) -> Book | None: ...

    def add(self, book: Book) -> None: ...

    def delete(self, book: Book) -> None: ...  # only when never lent (R8)

    def has_loan_history(self, book_id: UUID) -> bool: ...


class CopyRepository(Protocol):
    def get(self, copy_id: UUID) -> BookCopy: ...

    def get_for_update(self, copy_id: UUID) -> BookCopy: ...

    def get_by_barcode_for_update(self, barcode: Barcode) -> BookCopy: ...

    def find_by_barcode(self, barcode: Barcode) -> BookCopy | None: ...

    def list_for_book(self, book_id: UUID) -> Sequence[BookCopy]: ...

    def count_available(self, book_id: UUID) -> int: ...

    def add(self, copy: BookCopy) -> None: ...

    def delete(self, copy: BookCopy) -> None: ...  # hard delete with its book (R8)

    def next_barcode(self) -> Barcode: ...
