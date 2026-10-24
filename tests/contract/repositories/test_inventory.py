"""Contract suite: inventory repositories (plan 4.10).

Runs against the in-memory fakes now, and SQL in phase 6 (same tests).
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from library_manager.domains.common import Barcode, Conflict, Isbn, NotFound
from library_manager.domains.inventory import Book, CopyStatus
from tests.builders import make_book, make_book_copy


def test_get_raises_not_found(uow_factory) -> None:
    with uow_factory() as uow:
        with pytest.raises(NotFound):
            uow.books.get(uuid4())


def test_find_by_isbn_returns_none_when_absent(uow_factory) -> None:
    with uow_factory() as uow:
        assert uow.books.find_by_isbn(Isbn("9780201616224")) is None


def test_add_then_get_returns_equal_entity(uow_factory, seed) -> None:
    book = seed.book()
    with uow_factory() as uow:
        got = uow.books.get(book.id)
        assert got.id == book.id
        assert got.isbn == book.isbn
        assert got.title == book.title


def test_add_is_atomic_on_failure(uow_factory, seed) -> None:
    with pytest.raises(ValueError):
        with uow_factory() as uow:
            uow.books.add(make_book(title="Transient", isbn=Isbn("9780201616224")))
            raise ValueError("boom")
    # the rolled-back add must not be committed
    assert len(seed.store.books) == 0


def test_duplicate_isbn_raises_conflict(uow_factory, seed) -> None:
    book = seed.book()
    with pytest.raises(Conflict) as exc:
        with uow_factory() as uow:
            uow.books.add(Book(id=uuid4(), isbn=book.isbn, title="Other", author="X"))
    assert exc.value.code == "ISBN_EXISTS"


def test_versioned_update_conflict_is_rolled_back(uow_factory, seed) -> None:
    book = seed.book()
    with pytest.raises(Conflict) as exc:
        with uow_factory() as uow:
            uow.books.add(make_book(title="Transient", isbn=Isbn("9780201616224")))
            uow.books.add(Book(id=uuid4(), isbn=book.isbn, title="Dup", author="X"))
    assert exc.value.code == "ISBN_EXISTS"
    # the earlier write in the same block is rolled back with the conflict
    assert list(seed.store.books) == [book.id]


def test_copy_get_and_find_by_barcode(uow_factory, seed) -> None:
    copy = seed.copy()
    with uow_factory() as uow:
        assert uow.copies.get(copy.id).barcode == copy.barcode
        assert uow.copies.find_by_barcode(copy.barcode) is not None
        assert uow.copies.find_by_barcode(Barcode("ZZZZ-9999")) is None
        with pytest.raises(NotFound):
            uow.copies.get(uuid4())


def test_duplicate_barcode_raises_conflict(uow_factory, seed) -> None:
    copy = seed.copy()
    with pytest.raises(Conflict) as exc:
        with uow_factory() as uow:
            uow.copies.add(make_book_copy(book_id=copy.book_id, barcode=copy.barcode))
    assert exc.value.code == "BARCODE_EXISTS"


def test_count_available_counts_only_available(uow_factory, seed) -> None:
    book = seed.book()
    seed.copy(book_id=book.id, status=CopyStatus.AVAILABLE)
    seed.copy(book_id=book.id, status=CopyStatus.ON_LOAN)
    seed.copy(book_id=book.id, status=CopyStatus.AVAILABLE)
    with uow_factory() as uow:
        assert uow.copies.count_available(book.id) == 2


def test_next_barcode_is_unique_and_increasing(uow_factory) -> None:
    with uow_factory() as uow:
        first = uow.copies.next_barcode()
        second = uow.copies.next_barcode()
        assert first != second
        assert first.value < second.value


def test_has_loan_history_is_set_after_a_loan(uow_factory, seed) -> None:
    book = seed.book()
    copy = seed.copy(book_id=book.id)
    seed.loan(copy_id=copy.id, book_id=book.id)
    with uow_factory() as uow:
        assert uow.books.has_loan_history(book.id) is True
    other = seed.book()
    with uow_factory() as uow:
        assert uow.books.has_loan_history(other.id) is False


def test_get_by_barcode_for_update_raises_not_found(uow_factory) -> None:
    with uow_factory() as uow:
        with pytest.raises(NotFound):
            uow.copies.get_by_barcode_for_update(Barcode("NOPE-1234"))
