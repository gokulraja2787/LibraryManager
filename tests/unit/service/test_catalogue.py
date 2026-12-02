"""Unit tests for CatalogueServiceImpl (05-implementation-plan section 4.12) - R8, R9, R10."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from library_manager.domains.common import (
    Barcode,
    Conflict,
    Forbidden,
    Isbn,
    NotFound,
    Role,
    RuleViolation,
)
from library_manager.domains.inventory import Book, BookCopy, CopyStatus
from library_manager.domains.member import Loan, Reservation
from library_manager.dto.app.inventory import (
    BookCreateCommand,
    BookUpdateCommand,
    CopyCreateCommand,
    CopyStatusCommand,
    RemovalOutcome,
)
from library_manager.dto.common import Actor
from library_manager.service.impl.catalogue import CatalogueServiceImpl
from tests.builders import TODAY, make_book, make_book_copy, make_loan, make_reservation
from tests.fakes.in_memory import FixedClock, SequentialIds, make_fake_world

NOW = datetime(2026, 10, 24, 10, 0, tzinfo=UTC)

ISBN_A = "9780132350884"  # make_book default
ISBN_B = "9780201616224"
ISBN_10 = "0-306-40615-2"  # valid ISBN-10
ISBN_10_NORMALISED = "9780306406157"


@pytest.fixture
def fake_world() -> dict[str, Any]:
    return make_fake_world(now=NOW)


@pytest.fixture
def uow_factory(fake_world: dict[str, Any]) -> Any:
    return fake_world["uow"]


@pytest.fixture
def clock(fake_world: dict[str, Any]) -> FixedClock:
    return fake_world["clock"]


@pytest.fixture
def ids(fake_world: dict[str, Any]) -> SequentialIds:
    return fake_world["ids"]


@pytest.fixture
def catalogue(uow_factory: Any, clock: FixedClock, ids: SequentialIds) -> CatalogueServiceImpl:
    return CatalogueServiceImpl(uow_factory=uow_factory, clock=clock, ids=ids)


@pytest.fixture
def librarian() -> Actor:
    return Actor(user_id=uuid4(), role=Role.LIBRARIAN, member_id=None, session_id=uuid4())


@pytest.fixture
def member() -> Actor:
    return Actor(user_id=uuid4(), role=Role.MEMBER, member_id=uuid4(), session_id=uuid4())


def _store(fake_world: dict[str, Any]) -> Any:
    return fake_world["store"]


def _seed_book(store: Any, **kw: Any) -> Book:
    book = make_book(**kw)
    store.books[book.id] = book
    return book


def _seed_copy(store: Any, book_id: UUID, **kw: Any) -> BookCopy:
    copy = make_book_copy(book_id=book_id, **kw)
    store.copies[copy.id] = copy
    return copy


def _seed_loan(store: Any, copy_id: UUID, book_id: UUID, **kw: Any) -> Loan:
    loan = make_loan(copy_id=copy_id, book_id=book_id, **kw)
    store.loans[loan.id] = loan
    # mirrors InMemoryUnitOfWork.commit: every stored loan counts as loan history
    store.loan_history.setdefault(book_id, set()).add((book_id, copy_id))
    return loan


def _seed_reservation(store: Any, book_id: UUID, **kw: Any) -> Reservation:
    reservation = make_reservation(book_id=book_id, **kw)
    store.reservations[reservation.id] = reservation
    return reservation


# --------------------------------------------------------------------------- #
# R10: librarian only
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "method",
    ["add_book", "update_book", "remove_book", "add_copy", "change_copy_status"],
)
def test_member_actor_is_refused_on_every_catalogue_method(
    method: str,
    catalogue: CatalogueServiceImpl,
    member: Actor,
    fake_world: dict[str, Any],
) -> None:
    # 4.12: only librarians can add, update or remove books and add or change
    # copies (R10); a member actor gets Forbidden on all five methods.
    store = _store(fake_world)
    book_id, copy_id = uuid4(), uuid4()
    with pytest.raises(Forbidden) as exc:
        if method == "add_book":
            catalogue.add_book(member, BookCreateCommand(isbn=ISBN_A, title="T", author="A"))
        elif method == "update_book":
            catalogue.update_book(member, book_id, BookUpdateCommand(version=1))
        elif method == "remove_book":
            catalogue.remove_book(member, book_id)
        elif method == "add_copy":
            catalogue.add_copy(member, book_id, CopyCreateCommand())
        else:
            catalogue.change_copy_status(
                member, copy_id, CopyStatusCommand(status=CopyStatus.WITHDRAWN)
            )
    assert exc.value.code == "FORBIDDEN"
    assert store.books == {} and store.copies == {}  # nothing was staged


# --------------------------------------------------------------------------- #
# add_book
# --------------------------------------------------------------------------- #


def test_add_book_creates_book_and_initial_copies(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    book_id = catalogue.add_book(
        librarian,
        BookCreateCommand(
            isbn=ISBN_A,
            title="Clean Code",
            author="Robert C. Martin",
            publisher="Pearson",
            published_year=2008,
            initial_copies=2,
        ),
    )

    book = store.books[book_id]
    assert book.isbn == Isbn(ISBN_A)
    assert book.version == 1
    assert book.is_archived is False
    assert book.publisher == "Pearson"
    assert book.published_year == 2008

    copies = [c for c in store.copies.values() if c.book_id == book_id]
    assert len(copies) == 2
    for copy in copies:
        assert copy.status is CopyStatus.AVAILABLE
        assert copy.acquired_on == TODAY
    assert {c.barcode.value for c in copies} == {"BC-000001", "BC-000002"}


def test_add_book_with_zero_initial_copies_creates_no_copies(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    book_id = catalogue.add_book(
        librarian, BookCreateCommand(isbn=ISBN_A, title="T", author="A", initial_copies=0)
    )
    assert book_id in store.books
    assert store.copies == {}


def test_add_book_duplicate_isbn_raises_and_creates_nothing(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.12: duplicate ISBN gives ISBN_EXISTS.
    store = _store(fake_world)
    _seed_book(store)
    with pytest.raises(Conflict) as exc:
        catalogue.add_book(librarian, BookCreateCommand(isbn=ISBN_A, title="Other", author="X"))
    assert exc.value.code == "ISBN_EXISTS"
    assert len(store.books) == 1  # only the seeded book
    assert store.copies == {}


def test_add_book_stores_isbn10_as_isbn13(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.12: ISBN-10 input is stored as ISBN-13.
    store = _store(fake_world)
    book_id = catalogue.add_book(librarian, BookCreateCommand(isbn=ISBN_10, title="T", author="A"))
    assert store.books[book_id].isbn == Isbn(ISBN_10_NORMALISED)


def test_add_book_rejects_invalid_isbn(catalogue: CatalogueServiceImpl, librarian: Actor) -> None:
    with pytest.raises(RuleViolation) as exc:
        catalogue.add_book(librarian, BookCreateCommand(isbn="12345", title="T", author="A"))
    assert exc.value.code == "VALIDATION_ERROR"


def test_add_book_is_atomic_when_second_generated_barcode_collides(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.12: each write is atomic - a failure leaves the fake store unchanged.
    # The generator reaches a barcode that already exists on its second call;
    # the staged book and the first generated copy must both roll back.
    store = _store(fake_world)
    orphan = _seed_book(store, isbn=Isbn(ISBN_B), title="Orphan")
    _seed_copy(store, orphan.id, barcode=Barcode("BC-000002"))

    with pytest.raises(Conflict) as exc:
        catalogue.add_book(
            librarian,
            BookCreateCommand(isbn=ISBN_A, title="T", author="A", initial_copies=2),
        )
    assert exc.value.code == "BARCODE_EXISTS"
    assert list(store.books) == [orphan.id]  # the staged book rolled back
    assert [c.barcode.value for c in store.copies.values()] == ["BC-000002"]


# --------------------------------------------------------------------------- #
# add_copy
# --------------------------------------------------------------------------- #


def test_add_copy_stores_provided_barcode_uppercased(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    book = _seed_book(store)
    copy_id = catalogue.add_copy(librarian, book.id, CopyCreateCommand(barcode="bc-0042"))
    copy = store.copies[copy_id]
    assert copy.book_id == book.id
    assert copy.barcode == Barcode("BC-0042")
    assert copy.status is CopyStatus.AVAILABLE
    assert copy.acquired_on == TODAY


def test_add_copy_generates_barcode_when_omitted(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.12: barcode auto-generated when omitted.
    store = _store(fake_world)
    book = _seed_book(store)
    copy_id = catalogue.add_copy(librarian, book.id, CopyCreateCommand())
    copy = store.copies[copy_id]
    assert copy.barcode == Barcode("BC-000001")


def test_add_copy_uses_explicit_acquired_on(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    book = _seed_book(store)
    copy_id = catalogue.add_copy(
        librarian, book.id, CopyCreateCommand(acquired_on=date(2026, 1, 5))
    )
    assert store.copies[copy_id].acquired_on == date(2026, 1, 5)


def test_add_copy_duplicate_barcode_raises_and_adds_nothing(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.12: duplicate barcode gives BARCODE_EXISTS.
    store = _store(fake_world)
    book = _seed_book(store)
    other_book = _seed_book(store, isbn=Isbn(ISBN_B), title="Other")
    _seed_copy(store, other_book.id, barcode=Barcode("BC-9999"))
    with pytest.raises(Conflict) as exc:
        catalogue.add_copy(librarian, book.id, CopyCreateCommand(barcode="BC-9999"))
    assert exc.value.code == "BARCODE_EXISTS"
    assert [c.barcode.value for c in store.copies.values()] == ["BC-9999"]


def test_add_copy_to_archived_book_raises_and_adds_nothing(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.12: archived book gives BOOK_ARCHIVED.
    store = _store(fake_world)
    book = _seed_book(store, is_archived=True)
    with pytest.raises(RuleViolation) as exc:
        catalogue.add_copy(librarian, book.id, CopyCreateCommand())
    assert exc.value.code == "BOOK_ARCHIVED"
    assert store.copies == {}


def test_add_copy_to_unknown_book_raises_not_found(
    catalogue: CatalogueServiceImpl, librarian: Actor
) -> None:
    with pytest.raises(NotFound):
        catalogue.add_copy(librarian, uuid4(), CopyCreateCommand())


def test_add_copy_rejects_invalid_barcode(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    book = _seed_book(store)
    with pytest.raises(RuleViolation) as exc:
        catalogue.add_copy(librarian, book.id, CopyCreateCommand(barcode="abc"))
    assert exc.value.code == "VALIDATION_ERROR"
    assert store.copies == {}


# --------------------------------------------------------------------------- #
# update_book
# --------------------------------------------------------------------------- #


def test_update_book_updates_fields_and_bumps_version(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    book = _seed_book(store, title="Old Title", author="Old Author")
    catalogue.update_book(
        librarian,
        book.id,
        BookUpdateCommand(
            version=1, title="New Title", author="New Author", publisher="P", published_year=1999
        ),
    )
    updated = store.books[book.id]
    assert updated.title == "New Title"
    assert updated.author == "New Author"
    assert updated.publisher == "P"
    assert updated.published_year == 1999
    assert updated.version == 2


def test_update_book_with_stale_version_raises_and_changes_nothing(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.12: stale version gives VERSION_CONFLICT.
    store = _store(fake_world)
    book = _seed_book(store, title="Old Title")
    with pytest.raises(Conflict) as exc:
        catalogue.update_book(
            librarian, book.id, BookUpdateCommand(version=2, title="New Title")
        )
    assert exc.value.code == "VERSION_CONFLICT"
    assert store.books[book.id].title == "Old Title"
    assert store.books[book.id].version == 1


def test_update_book_isbn_taken_by_other_book_raises_and_changes_nothing(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    book = _seed_book(store)
    _seed_book(store, isbn=Isbn(ISBN_B), title="Other")
    with pytest.raises(Conflict) as exc:
        catalogue.update_book(librarian, book.id, BookUpdateCommand(version=1, isbn=ISBN_B))
    assert exc.value.code == "ISBN_EXISTS"
    assert store.books[book.id].isbn == Isbn(ISBN_A)
    assert store.books[book.id].version == 1


def test_update_book_to_own_isbn_is_allowed(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    book = _seed_book(store)
    catalogue.update_book(librarian, book.id, BookUpdateCommand(version=1, isbn=ISBN_A))
    assert store.books[book.id].isbn == Isbn(ISBN_A)
    assert store.books[book.id].version == 2


def test_update_book_unknown_book_raises_not_found(
    catalogue: CatalogueServiceImpl, librarian: Actor
) -> None:
    with pytest.raises(NotFound):
        catalogue.update_book(librarian, uuid4(), BookUpdateCommand(version=1, title="X"))


# --------------------------------------------------------------------------- #
# remove_book (R8)
# --------------------------------------------------------------------------- #


def test_remove_book_never_lent_deletes_book_and_copies(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.12: never lent gives DELETED.
    store = _store(fake_world)
    book = _seed_book(store)
    _seed_copy(store, book.id, barcode=Barcode("BC-1001"))
    result = catalogue.remove_book(librarian, book.id)
    assert result.outcome is RemovalOutcome.DELETED
    assert store.books == {}
    assert store.copies == {}


def test_remove_book_never_lent_without_copies_deletes_book(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    book = _seed_book(store)
    result = catalogue.remove_book(librarian, book.id)
    assert result.outcome is RemovalOutcome.DELETED
    assert store.books == {}


def test_remove_book_lent_before_archives_instead_of_deleting(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.12: lent before gives ARCHIVED.
    store = _store(fake_world)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, barcode=Barcode("BC-2001"))
    _seed_loan(store, copy.id, book.id, returned_at=NOW + timedelta(days=1))

    result = catalogue.remove_book(librarian, book.id)

    assert result.outcome is RemovalOutcome.ARCHIVED
    assert store.books[book.id].is_archived is True
    assert copy.id in store.copies  # copies survive archiving
    assert store.loans  # the loan and its history stay


@pytest.mark.parametrize("lent_before", [False, True], ids=["never_lent", "lent_before"])
@pytest.mark.parametrize(
    "in_use_status", [CopyStatus.ON_LOAN, CopyStatus.ON_HOLD_SHELF], ids=["on_loan", "hold_shelf"]
)
def test_remove_book_refused_when_copy_in_circulation(
    catalogue: CatalogueServiceImpl,
    librarian: Actor,
    fake_world: dict[str, Any],
    in_use_status: CopyStatus,
    lent_before: bool,
) -> None:
    # 4.12: copy on loan or on hold shelf gives BOOK_IN_USE for both cases,
    # and nothing changes.
    store = _store(fake_world)
    book = _seed_book(store)
    in_use = _seed_copy(store, book.id, barcode=Barcode("BC-3001"), status=in_use_status)
    if lent_before:
        _seed_loan(store, _seed_copy(store, book.id, barcode=Barcode("BC-3002")).id, book.id,
                   returned_at=NOW + timedelta(days=1))

    with pytest.raises(RuleViolation) as exc:
        catalogue.remove_book(librarian, book.id)
    assert exc.value.code == "BOOK_IN_USE"

    # nothing changed
    assert store.books[book.id].is_archived is False
    assert in_use.id in store.copies
    assert store.copies[in_use.id].status is in_use_status


@pytest.mark.parametrize("lent_before", [False, True], ids=["never_lent", "lent_before"])
def test_remove_book_refused_when_reservation_open(
    catalogue: CatalogueServiceImpl,
    librarian: Actor,
    fake_world: dict[str, Any],
    lent_before: bool,
) -> None:
    # 4.12: open reservation gives BOOK_IN_USE for both cases, and nothing
    # changes. The copy is available, so only the reservation triggers it.
    store = _store(fake_world)
    book = _seed_book(store)
    available = _seed_copy(store, book.id, barcode=Barcode("BC-4001"))
    if lent_before:
        _seed_loan(
            store, _seed_copy(store, book.id, barcode=Barcode("BC-4002")).id, book.id,
            returned_at=NOW + timedelta(days=1),
        )
    _seed_reservation(store, book.id)

    with pytest.raises(RuleViolation) as exc:
        catalogue.remove_book(librarian, book.id)
    assert exc.value.code == "BOOK_IN_USE"

    # nothing changed
    assert store.books[book.id].is_archived is False
    assert available.id in store.copies
    assert len(store.reservations) == 1


def test_remove_book_unknown_book_raises_not_found(
    catalogue: CatalogueServiceImpl, librarian: Actor
) -> None:
    with pytest.raises(NotFound):
        catalogue.remove_book(librarian, uuid4())


# --------------------------------------------------------------------------- #
# change_copy_status (R9)
# --------------------------------------------------------------------------- #


def test_change_copy_status_withdraws_available_copy(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, barcode=Barcode("BC-5001"))
    catalogue.change_copy_status(librarian, copy.id, CopyStatusCommand(status=CopyStatus.WITHDRAWN))
    assert store.copies[copy.id].status is CopyStatus.WITHDRAWN


@pytest.mark.parametrize(
    "status",
    [CopyStatus.ON_LOAN, CopyStatus.ON_HOLD_SHELF, CopyStatus.LOST],
    ids=["on_loan", "hold_shelf", "lost"],
)
def test_change_copy_status_refuses_withdrawing_non_available_copy(
    catalogue: CatalogueServiceImpl,
    librarian: Actor,
    fake_world: dict[str, Any],
    status: CopyStatus,
) -> None:
    # 4.12: withdrawing a non-available copy gives COPY_NOT_WITHDRAWABLE.
    store = _store(fake_world)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, barcode=Barcode("BC-5002"), status=status)
    with pytest.raises(RuleViolation) as exc:
        catalogue.change_copy_status(
            librarian, copy.id, CopyStatusCommand(status=CopyStatus.WITHDRAWN)
        )
    assert exc.value.code == "COPY_NOT_WITHDRAWABLE"
    assert store.copies[copy.id].status is status  # untouched


def test_change_copy_status_cannot_reach_circulation_states(
    catalogue: CatalogueServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # ON_LOAN / ON_HOLD_SHELF are set only by issue and return (R4), never by
    # a librarian status change.
    store = _store(fake_world)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, barcode=Barcode("BC-5003"))
    with pytest.raises(RuleViolation) as exc:
        catalogue.change_copy_status(
            librarian, copy.id, CopyStatusCommand(status=CopyStatus.ON_LOAN)
        )
    assert exc.value.code == "INVALID_STATUS_TRANSITION"
    assert store.copies[copy.id].status is CopyStatus.AVAILABLE


def test_change_copy_status_unknown_copy_raises_not_found(
    catalogue: CatalogueServiceImpl, librarian: Actor
) -> None:
    with pytest.raises(NotFound):
        catalogue.change_copy_status(
            librarian, uuid4(), CopyStatusCommand(status=CopyStatus.WITHDRAWN)
        )
