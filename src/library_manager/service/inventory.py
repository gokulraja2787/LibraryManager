"""Catalogue service interfaces (04-interfaces section 7)."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from library_manager.dto.app.inventory import (
    BookCreateCommand,
    BookSummaryView,
    BookUpdateCommand,
    BookView,
    CopyCreateCommand,
    CopyStatusCommand,
    CopyView,
    RemovalResult,
)
from library_manager.dto.app.queries import BookQuery
from library_manager.dto.common import Actor, Page, PageRequest


class CatalogueService(Protocol):
    def add_book(self, actor: Actor, cmd: BookCreateCommand) -> UUID: ...

    def update_book(self, actor: Actor, book_id: UUID, cmd: BookUpdateCommand) -> None: ...

    def remove_book(
        self, actor: Actor, book_id: UUID
    ) -> RemovalResult: ...  # DELETED | ARCHIVED (R8)

    def add_copy(self, actor: Actor, book_id: UUID, cmd: CopyCreateCommand) -> UUID: ...

    def change_copy_status(self, actor: Actor, copy_id: UUID, cmd: CopyStatusCommand) -> None: ...


class CatalogueQueryService(Protocol):
    def list_books(
        self, actor: Actor, query: BookQuery, page: PageRequest
    ) -> Page[BookSummaryView]: ...

    def get_book(self, actor: Actor, book_id: UUID) -> BookView: ...

    def list_copies(
        self, actor: Actor, book_id: UUID, page: PageRequest
    ) -> Page[CopyView]: ...  # librarian only

    def get_copy(self, actor: Actor, copy_id: UUID) -> CopyView: ...  # librarian only
