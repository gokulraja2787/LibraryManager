"""Unit tests for CirculationServiceImpl (05-implementation-plan section 4.15) - R1-R7, R10."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from library_manager.domains.common import (
    Barcode,
    Conflict,
    Forbidden,
    NotFound,
    Role,
    RuleViolation,
)
from library_manager.domains.inventory import Book, BookCopy, CopyStatus
from library_manager.domains.member import (
    Loan,
    LoanStatus,
    LoanVersionKind,
    Member,
    MemberStatus,
    Reservation,
    ReservationStatus,
)
from library_manager.dto.app.member import LoanView, RenewBlockedReason
from library_manager.dto.common import Actor, BookRef, CopyRef, MemberRef
from library_manager.events.base import DomainEvent
from library_manager.events.member import (
    LoanIssued,
    LoanRenewed,
    LoanReturned,
    ReservationReady,
)
from library_manager.service.impl.member.circulation import CirculationServiceImpl
from tests.builders import (
    NOW,
    TODAY,
    make_book,
    make_book_copy,
    make_loan,
    make_member,
    make_reservation,
)
from tests.fakes.in_memory import make_fake_world

DUE_AFTER_ISSUE = TODAY + timedelta(days=31)  # R1: today + 31 days
PICKUP_DEADLINE = NOW + timedelta(days=3)  # R7a: now + 3 days


@pytest.fixture
def fake_world() -> dict[str, Any]:
    return make_fake_world(now=NOW)


@pytest.fixture
def uow_factory(fake_world: dict[str, Any]) -> Any:
    return fake_world["uow"]


@pytest.fixture
def service(uow_factory: Any, fake_world: dict[str, Any]) -> CirculationServiceImpl:
    return CirculationServiceImpl(
        uow_factory=uow_factory,
        policy=fake_world["policy"],
        clock=fake_world["clock"],
        ids=fake_world["ids"],
    )


@pytest.fixture
def librarian() -> Actor:
    return Actor(user_id=uuid4(), role=Role.LIBRARIAN, member_id=None, session_id=uuid4())


def _store(fake_world: dict[str, Any]) -> Any:
    return fake_world["store"]


def _seed_member(store: Any, **kw: Any) -> Member:
    member = make_member(**kw)
    store.members[member.id] = member
    return member


def _seed_book(store: Any, **kw: Any) -> Book:
    book = make_book(**kw)
    store.books[book.id] = book
    return book


def _seed_copy(store: Any, book_id: UUID, **kw: Any) -> BookCopy:
    if "barcode" not in kw:
        kw["barcode"] = Barcode(f"BC-{uuid4().hex[:6]}")  # unique per copy
    copy = make_book_copy(book_id=book_id, **kw)
    store.copies[copy.id] = copy
    return copy


def _seed_loan(store: Any, member_id: UUID, copy_id: UUID, book_id: UUID, **kw: Any) -> Loan:
    loan = make_loan(member_id=member_id, copy_id=copy_id, book_id=book_id, **kw)
    store.loans[loan.id] = loan
    return loan


def _seed_active_loan(store: Any, member_id: UUID, book_id: UUID, **kw: Any) -> Loan:
    """An active loan with its copy on loan (the normal pair while out)."""
    copy = _seed_copy(store, book_id, status=CopyStatus.ON_LOAN)
    return _seed_loan(store, member_id, copy.id, book_id, **kw)


def _seed_reservation(store: Any, book_id: UUID, **kw: Any) -> Reservation:
    reservation = make_reservation(book_id=book_id, **kw)
    store.reservations[reservation.id] = reservation
    return reservation


def _member_actor(member: Member) -> Actor:
    """An authenticated member actor: user and member ids from the stored pair."""
    return Actor(user_id=member.user_id, role=Role.MEMBER, member_id=member.id, session_id=uuid4())


def _capture[E: DomainEvent](fake_world: dict[str, Any], event_type: type[E]) -> list[E]:
    """Subscribe a recorder for ``event_type``; returns the captured events."""
    captured: list[E] = []
    fake_world["bus"].subscribe(event_type, captured.append)
    return captured


def _locking_service(fake_world: dict[str, Any]) -> tuple[CirculationServiceImpl, dict[str, Any]]:
    """A service whose UoWs are remembered, so tests can read ``lock_order``."""
    seen: dict[str, Any] = {}
    base_factory = fake_world["uow"]

    def factory() -> Any:
        uow = base_factory()
        seen["uow"] = uow
        return uow

    return (
        CirculationServiceImpl(
            uow_factory=factory,
            policy=fake_world["policy"],
            clock=fake_world["clock"],
            ids=fake_world["ids"],
        ),
        seen,
    )


def _lock_kinds(seen: dict[str, Any]) -> list[str]:
    return [kind for kind, _ in seen["uow"].lock_order]


# --------------------------------------------------------------------------- #
# R10: librarian only (issue, return)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("method", ["issue", "return_copy"])
def test_member_actor_is_refused_on_issue_and_return(
    method: str,
    service: CirculationServiceImpl,
    fake_world: dict[str, Any],
) -> None:
    # 4.15 / R10: members cannot issue or return; renew is the member-facing
    # method and is covered under its own rules (ownership).
    store = _store(fake_world)
    actor = _member_actor(_seed_member(store))
    with pytest.raises(Forbidden) as exc:
        if method == "issue":
            service.issue(actor, uuid4(), "BC-0001")
        else:
            service.return_copy(actor, "BC-0001")
    assert exc.value.code == "FORBIDDEN"
    assert store.loans == {} and store.copies == {}  # nothing staged


# --------------------------------------------------------------------------- #
# issue
# --------------------------------------------------------------------------- #


def test_issue_happy_path_creates_loan_and_marks_copy_on_loan(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R1: happy path - loan with due date today + 31, copy ON_LOAN,
    # LoanIssued recorded.
    store = _store(fake_world)
    captured = _capture(fake_world, LoanIssued)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id)

    loan_id = service.issue(librarian, member.id, copy.barcode.value)

    loan = store.loans[loan_id]
    assert loan.member_id == member.id
    assert loan.copy_id == copy.id
    assert loan.book_id == book.id
    assert loan.issued_at == NOW
    assert loan.due_date == DUE_AFTER_ISSUE  # R1
    assert loan.current_version == 1
    assert len(loan.versions) == 1
    assert loan.versions[0].kind is LoanVersionKind.ISSUE
    assert loan.versions[0].performed_by == librarian.user_id  # the audit trail
    assert loan.returned_at is None
    assert store.copies[copy.id].status is CopyStatus.ON_LOAN
    assert captured == [
        LoanIssued(occurred_at=NOW, loan_id=loan_id, member_id=member.id, book_id=book.id)
    ]


@pytest.mark.parametrize(
    "status", [MemberStatus.SUSPENDED, MemberStatus.CLOSED], ids=["suspended", "closed"]
)
def test_issue_refused_when_member_not_active(
    status: MemberStatus,
    service: CirculationServiceImpl,
    librarian: Actor,
    fake_world: dict[str, Any],
) -> None:
    # 4.15 / R3: a non-ACTIVE member cannot borrow; nothing is created.
    store = _store(fake_world)
    captured = _capture(fake_world, LoanIssued)
    member = _seed_member(store, status=status)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id)

    with pytest.raises(RuleViolation) as exc:
        service.issue(librarian, member.id, copy.barcode.value)

    assert exc.value.code == "MEMBER_NOT_ACTIVE"
    assert store.copies[copy.id].status is CopyStatus.AVAILABLE  # untouched
    assert store.loans == {}
    assert captured == []


def test_issue_with_four_active_loans_is_still_allowed(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R2: four active loans is allowed (the limit is five).
    store = _store(fake_world)
    member = _seed_member(store)
    book = _seed_book(store)
    for _ in range(4):
        _seed_active_loan(store, member.id, book.id)
    copy = _seed_copy(store, book.id)  # the fifth, still available

    loan_id = service.issue(librarian, member.id, copy.barcode.value)

    assert loan_id in store.loans
    assert sum(1 for loan in store.loans.values() if loan.returned_at is None) == 5


def test_issue_refused_at_the_active_loan_limit(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R2: five active loans refuses the sixth.
    store = _store(fake_world)
    captured = _capture(fake_world, LoanIssued)
    member = _seed_member(store)
    book = _seed_book(store)
    for _ in range(5):
        _seed_active_loan(store, member.id, book.id)
    copy = _seed_copy(store, book.id)

    with pytest.raises(RuleViolation) as exc:
        service.issue(librarian, member.id, copy.barcode.value)

    assert exc.value.code == "LOAN_LIMIT_REACHED"
    assert store.copies[copy.id].status is CopyStatus.AVAILABLE  # untouched
    assert len(store.loans) == 5  # no new loan
    assert captured == []


def test_issue_refused_when_member_has_an_overdue_loan(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R3: any overdue loan blocks new borrowing.
    store = _store(fake_world)
    member = _seed_member(store)
    book = _seed_book(store)
    # issued 40 days ago: its due date (31 days later) is 9 days past
    _seed_active_loan(store, member.id, book.id, issued_on=TODAY - timedelta(days=40))
    copy = _seed_copy(store, book.id)

    with pytest.raises(RuleViolation) as exc:
        service.issue(librarian, member.id, copy.barcode.value)

    assert exc.value.code == "MEMBER_HAS_OVERDUE"
    assert store.copies[copy.id].status is CopyStatus.AVAILABLE  # untouched
    assert len(store.loans) == 1


def test_issue_refused_when_copy_on_loan(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R4: a copy that is out cannot be issued again.
    store = _store(fake_world)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    _seed_loan(store, member.id, copy.id, book.id)

    with pytest.raises(RuleViolation) as exc:
        service.issue(librarian, member.id, copy.barcode.value)

    assert exc.value.code == "COPY_NOT_AVAILABLE"
    assert len(store.loans) == 1  # the pre-existing loan only; no new one


@pytest.mark.parametrize(
    "status", [CopyStatus.WITHDRAWN, CopyStatus.LOST], ids=["withdrawn", "lost"]
)
def test_issue_refused_when_copy_withdrawn_or_lost(
    status: CopyStatus,
    service: CirculationServiceImpl,
    librarian: Actor,
    fake_world: dict[str, Any],
) -> None:
    # 4.15 / R4: withdrawn and lost copies are not issuable.
    store = _store(fake_world)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=status)

    with pytest.raises(RuleViolation) as exc:
        service.issue(librarian, member.id, copy.barcode.value)

    assert exc.value.code == "COPY_NOT_AVAILABLE"
    assert store.copies[copy.id].status is status  # untouched


def test_issue_refused_for_unknown_barcode(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15: unknown barcode gives NOT_FOUND.
    store = _store(fake_world)
    member = _seed_member(store)
    with pytest.raises(NotFound) as exc:
        service.issue(librarian, member.id, "BC-9999")
    assert exc.value.code == "NOT_FOUND"
    assert store.loans == {}


def test_issue_refused_for_malformed_barcode(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    member = _seed_member(store)
    with pytest.raises(RuleViolation) as exc:
        service.issue(librarian, member.id, "abc")  # too short
    assert exc.value.code == "VALIDATION_ERROR"
    assert store.loans == {}


def test_issue_refused_for_unknown_member(
    service: CirculationServiceImpl, librarian: Actor
) -> None:
    with pytest.raises(NotFound):
        service.issue(librarian, uuid4(), "BC-0001")


def test_issue_copy_on_hold_shelf_for_other_member_refused(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R4: an ON_HOLD_SHELF copy can only be issued to the member whose
    # READY reservation holds it.
    store = _store(fake_world)
    reserver = _seed_member(store)
    borrower = _seed_member(store, full_name="Bob", email="bob@example.com")
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_HOLD_SHELF)
    reservation = _seed_reservation(
        store, book.id, member_id=reserver.id, status=ReservationStatus.READY, copy_id=copy.id
    )

    with pytest.raises(RuleViolation) as exc:
        service.issue(librarian, borrower.id, copy.barcode.value)

    assert exc.value.code == "COPY_RESERVED_FOR_OTHER"
    assert store.copies[copy.id].status is CopyStatus.ON_HOLD_SHELF  # untouched
    assert store.reservations[reservation.id].status is ReservationStatus.READY  # untouched
    assert store.loans == {}


def test_issue_copy_on_hold_shelf_to_reserving_member_fulfils_reservation(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R4: for the reserving member the issue works and the
    # reservation becomes FULFILLED.
    store = _store(fake_world)
    captured = _capture(fake_world, LoanIssued)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_HOLD_SHELF)
    reservation = _seed_reservation(
        store, book.id, member_id=member.id, status=ReservationStatus.READY, copy_id=copy.id
    )

    loan_id = service.issue(librarian, member.id, copy.barcode.value)

    assert loan_id in store.loans
    assert store.copies[copy.id].status is CopyStatus.ON_LOAN
    assert store.reservations[reservation.id].status is ReservationStatus.FULFILLED
    assert len(captured) == 1  # LoanIssued for the new loan


def test_issue_check_order_is_deterministic(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15: member checks run before copy checks, and within the member
    # checks in a fixed order (status, limit, overdue). A member failing
    # several checks at once is refused at the first member check, never at
    # a copy check.
    store = _store(fake_world)
    book = _seed_book(store)
    on_loan = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)  # the copy fails too

    # (1) suspended and at the limit: the status check reports first
    suspended = _seed_member(store, status=MemberStatus.SUSPENDED)
    for _ in range(5):
        _seed_active_loan(store, suspended.id, book.id)
    with pytest.raises(RuleViolation) as exc:
        service.issue(librarian, suspended.id, on_loan.barcode.value)
    assert exc.value.code == "MEMBER_NOT_ACTIVE"  # not COPY_NOT_AVAILABLE

    # (2) active and at the limit: the limit reports before the copy check
    at_limit = _seed_member(store, full_name="Amy", email="amy@example.com")
    for _ in range(5):
        _seed_active_loan(store, at_limit.id, book.id)
    with pytest.raises(RuleViolation) as exc:
        service.issue(librarian, at_limit.id, on_loan.barcode.value)
    assert exc.value.code == "LOAN_LIMIT_REACHED"  # not COPY_NOT_AVAILABLE

    # (3) active with an overdue loan AND at the limit: the limit is checked
    # before overdue
    overdue = _seed_member(store, full_name="Odie", email="odie@example.com")
    for _ in range(4):
        _seed_active_loan(store, overdue.id, book.id)
    _seed_active_loan(store, overdue.id, book.id, issued_on=TODAY - timedelta(days=40))
    with pytest.raises(RuleViolation) as exc:
        service.issue(librarian, overdue.id, on_loan.barcode.value)
    assert exc.value.code == "LOAN_LIMIT_REACHED"  # not MEMBER_HAS_OVERDUE


def test_issue_rolls_back_and_publishes_nothing_when_the_loan_cannot_be_stored(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15: atomic - a failure after the checks (the copy already has an
    # active loan row) rolls back the whole transaction and publishes
    # nothing.
    store = _store(fake_world)
    captured = _capture(fake_world, LoanIssued)
    member = _seed_member(store)
    book = _seed_book(store)
    # inconsistent state: the copy says AVAILABLE but an active loan row
    # exists for it; the repository's uniqueness guard trips on add().
    copy = _seed_copy(store, book.id)
    _seed_loan(store, member.id, copy.id, book.id)

    with pytest.raises(Conflict) as exc:
        service.issue(librarian, member.id, copy.barcode.value)

    assert exc.value.code == "COPY_NOT_AVAILABLE"
    assert store.copies[copy.id].status is CopyStatus.AVAILABLE  # mark_on_loan rolled back
    assert len(store.loans) == 1  # no second loan
    assert captured == []


# --------------------------------------------------------------------------- #
# return
# --------------------------------------------------------------------------- #


def test_return_with_no_waiting_reservations_makes_copy_available(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R6: no waiting reservation - the copy goes back AVAILABLE and
    # nothing is held.
    store = _store(fake_world)
    captured = _capture(fake_world, LoanReturned)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    loan = _seed_loan(store, member.id, copy.id, book.id)

    outcome = service.return_copy(librarian, copy.barcode.value)

    assert store.loans[loan.id].returned_at == NOW
    assert store.copies[copy.id].status is CopyStatus.AVAILABLE
    assert outcome.copy_status is CopyStatus.AVAILABLE
    assert outcome.reservation_ready is None
    assert captured == [
        LoanReturned(occurred_at=NOW, loan_id=loan.id, member_id=member.id, returned_late=False)
    ]


def test_return_outcome_carries_the_closed_loan(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15: the outcome's loan is the closed loan as a read model - the
    # member and book details, the return, and no renewal left to do.
    store = _store(fake_world)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    loan = _seed_loan(store, member.id, copy.id, book.id)

    outcome = service.return_copy(librarian, copy.barcode.value)

    view: LoanView = outcome.loan
    assert view.id == loan.id
    assert view.member == MemberRef(member.id, member.membership_no, member.full_name)
    assert view.book == BookRef(book.id, book.isbn.value, book.title, book.author)
    assert view.copy == CopyRef(copy.id, copy.barcode.value)
    assert view.status is LoanStatus.RETURNED
    assert view.issued_at == loan.issued_at
    assert view.due_date == loan.due_date
    assert view.returned_at == NOW
    assert view.current_version == 1
    assert view.renewals_used == 0
    assert view.renewals_remaining == 2
    assert view.is_overdue is False
    assert view.days_overdue == 0
    assert view.can_renew is False
    assert view.renew_blocked_reason is RenewBlockedReason.LOAN_NOT_ACTIVE


def test_return_with_waiting_reservations_holds_copy_for_the_oldest(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R6, R7a: the copy goes to the hold shelf, the OLDEST waiting
    # reservation becomes READY with a now + 3 day deadline, the others stay
    # WAITING, and the outcome carries the reserver's details.
    store = _store(fake_world)
    ready_events = _capture(fake_world, ReservationReady)
    member = _seed_member(store)
    first_reserver = _seed_member(store, full_name="First", email="first@example.com")
    second_reserver = _seed_member(store, full_name="Second", email="second@example.com")
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    _seed_loan(store, member.id, copy.id, book.id)
    first = _seed_reservation(
        store,
        book.id,
        member_id=first_reserver.id,
        status=ReservationStatus.WAITING,
        reserved_at=NOW,
    )
    second = _seed_reservation(
        store,
        book.id,
        member_id=second_reserver.id,
        status=ReservationStatus.WAITING,
        reserved_at=NOW + timedelta(days=1),
    )

    outcome = service.return_copy(librarian, copy.barcode.value)

    assert store.copies[copy.id].status is CopyStatus.ON_HOLD_SHELF
    assert outcome.copy_status is CopyStatus.ON_HOLD_SHELF

    held = store.reservations[first.id]
    assert held.status is ReservationStatus.READY
    assert held.copy_id == copy.id
    assert held.ready_at == NOW
    assert held.pickup_deadline == PICKUP_DEADLINE  # R7a
    assert store.reservations[second.id].status is ReservationStatus.WAITING  # stays queued

    assert ready_events == [
        ReservationReady(
            occurred_at=NOW,
            reservation_id=first.id,
            member_id=first_reserver.id,
            pickup_deadline=PICKUP_DEADLINE,
        )
    ]

    assert outcome.reservation_ready is not None
    assert outcome.reservation_ready.reservation_id == first.id
    assert outcome.reservation_ready.member == MemberRef(
        first_reserver.id, first_reserver.membership_no, first_reserver.full_name
    )
    assert outcome.reservation_ready.pickup_deadline == PICKUP_DEADLINE


def test_return_late_sets_returned_late_on_the_event(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15: a late return sets returned_late in LoanReturned.
    store = _store(fake_world)
    captured = _capture(fake_world, LoanReturned)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    # issued 40 days ago: due 9 days ago
    loan = _seed_loan(store, member.id, copy.id, book.id, issued_on=TODAY - timedelta(days=40))

    outcome = service.return_copy(librarian, copy.barcode.value)

    assert captured == [
        LoanReturned(occurred_at=NOW, loan_id=loan.id, member_id=member.id, returned_late=True)
    ]
    assert outcome.loan.returned_at == NOW


def test_return_refused_when_copy_not_on_loan(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15: returning a copy that is not on loan gives LOAN_NOT_ACTIVE.
    store = _store(fake_world)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id)  # AVAILABLE

    with pytest.raises(RuleViolation) as exc:
        service.return_copy(librarian, copy.barcode.value)

    assert exc.value.code == "LOAN_NOT_ACTIVE"
    assert store.copies[copy.id].status is CopyStatus.AVAILABLE  # untouched


def test_return_refused_when_copy_on_loan_has_no_active_loan_row(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # Defensive: a copy that says ON_LOAN without an active loan row still
    # reports LOAN_NOT_ACTIVE.
    store = _store(fake_world)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)

    with pytest.raises(RuleViolation) as exc:
        service.return_copy(librarian, copy.barcode.value)

    assert exc.value.code == "LOAN_NOT_ACTIVE"
    assert store.copies[copy.id].status is CopyStatus.ON_LOAN  # untouched


def test_return_refused_for_unknown_barcode(
    service: CirculationServiceImpl, librarian: Actor
) -> None:
    # 4.15: unknown barcode gives NOT_FOUND.
    with pytest.raises(NotFound) as exc:
        service.return_copy(librarian, "BC-9999")
    assert exc.value.code == "NOT_FOUND"


def test_return_refused_for_malformed_barcode(
    service: CirculationServiceImpl, librarian: Actor
) -> None:
    with pytest.raises(RuleViolation) as exc:
        service.return_copy(librarian, "abc")
    assert exc.value.code == "VALIDATION_ERROR"


# --------------------------------------------------------------------------- #
# renew
# --------------------------------------------------------------------------- #


def test_renew_happy_path_appends_version_and_extends_due_date(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R7: renewal appends a version and sets the due date to the
    # renewal date + 31 (not the old due date + 31).
    store = _store(fake_world)
    captured = _capture(fake_world, LoanRenewed)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    # issued 10 days ago: due in 21 days
    loan = _seed_loan(store, member.id, copy.id, book.id, issued_on=TODAY - timedelta(days=10))
    assert loan.due_date == TODAY + timedelta(days=21)

    service.renew(librarian, loan.id, expected_version=1)

    renewed = store.loans[loan.id]
    assert renewed.current_version == 2
    assert renewed.due_date == DUE_AFTER_ISSUE  # renewal date + 31
    assert len(renewed.versions) == 2
    assert renewed.versions[1].kind is LoanVersionKind.RENEWAL
    assert renewed.versions[1].performed_by == librarian.user_id
    assert renewed.versions[1].created_at == NOW
    assert captured == [
        LoanRenewed(
            occurred_at=NOW, loan_id=loan.id, version_no=2, due_date=DUE_AFTER_ISSUE
        )
    ]


def test_renew_twice_with_same_expected_version_uses_one_renewal(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R7: the double-click case - the second identical call gets
    # VERSION_CONFLICT and does not consume a second renewal.
    store = _store(fake_world)
    captured = _capture(fake_world, LoanRenewed)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    loan = _seed_loan(store, member.id, copy.id, book.id, issued_on=TODAY - timedelta(days=10))

    service.renew(librarian, loan.id, expected_version=1)
    with pytest.raises(Conflict) as exc:
        service.renew(librarian, loan.id, expected_version=1)

    assert exc.value.code == "VERSION_CONFLICT"
    renewed = store.loans[loan.id]
    assert renewed.current_version == 2  # exactly one renewal
    assert len(renewed.versions) == 2
    assert len(captured) == 1  # only the first renewal was committed


def test_renew_stale_expected_version_gives_version_conflict(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    loan = _seed_loan(store, member.id, copy.id, book.id)

    with pytest.raises(Conflict) as exc:
        service.renew(librarian, loan.id, expected_version=99)

    assert exc.value.code == "VERSION_CONFLICT"
    assert store.loans[loan.id].current_version == 1  # untouched
    assert store.loans[loan.id].due_date == loan.due_date


def test_renew_refused_when_loan_returned(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R7: LOAN_NOT_ACTIVE for a returned loan.
    store = _store(fake_world)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id)
    loan = _seed_loan(store, member.id, copy.id, book.id, returned_at=NOW)

    with pytest.raises(RuleViolation) as exc:
        service.renew(librarian, loan.id, expected_version=1)

    assert exc.value.code == "LOAN_NOT_ACTIVE"


def test_renew_refused_when_loan_overdue(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R7: LOAN_OVERDUE (renewal is allowed on the due date itself;
    # the day after is refused - the entity level covers the boundary).
    store = _store(fake_world)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    loan = _seed_loan(store, member.id, copy.id, book.id, issued_on=TODAY - timedelta(days=40))

    with pytest.raises(RuleViolation) as exc:
        service.renew(librarian, loan.id, expected_version=1)

    assert exc.value.code == "LOAN_OVERDUE"


def test_renew_refused_when_renewal_limit_reached(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R7: RENEWAL_LIMIT_REACHED after two renewals; the loan keeps
    # exactly three versions.
    store = _store(fake_world)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    loan = _seed_loan(store, member.id, copy.id, book.id, renewals=2)

    with pytest.raises(RuleViolation) as exc:
        service.renew(librarian, loan.id, expected_version=3)

    assert exc.value.code == "RENEWAL_LIMIT_REACHED"
    assert store.loans[loan.id].current_version == 3


def test_renew_refused_when_book_has_waiting_reservations(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R7: BOOK_HAS_WAITING_RESERVATIONS - the waiter gets the copy.
    store = _store(fake_world)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    loan = _seed_loan(store, member.id, copy.id, book.id)
    other = _seed_member(store, full_name="Waiter", email="waiter@example.com")
    _seed_reservation(store, book.id, member_id=other.id, status=ReservationStatus.WAITING)

    with pytest.raises(RuleViolation) as exc:
        service.renew(librarian, loan.id, expected_version=1)

    assert exc.value.code == "BOOK_HAS_WAITING_RESERVATIONS"


def test_renew_refused_when_member_not_active(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R3: a suspended member cannot renew.
    store = _store(fake_world)
    member = _seed_member(store, status=MemberStatus.SUSPENDED)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    loan = _seed_loan(store, member.id, copy.id, book.id)

    with pytest.raises(RuleViolation) as exc:
        service.renew(librarian, loan.id, expected_version=1)

    assert exc.value.code == "MEMBER_NOT_ACTIVE"


def test_renew_refused_when_member_has_other_overdue_loan(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R3: MEMBER_HAS_OVERDUE only when a DIFFERENT loan is overdue.
    store = _store(fake_world)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    loan = _seed_loan(store, member.id, copy.id, book.id)  # this one: not overdue
    other_copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    _seed_loan(store, member.id, other_copy.id, book.id, issued_on=TODAY - timedelta(days=40))

    with pytest.raises(RuleViolation) as exc:
        service.renew(librarian, loan.id, expected_version=1)

    assert exc.value.code == "MEMBER_HAS_OVERDUE"


def test_renew_reports_loan_level_blockers_before_member_level(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15 / decision 4: loan-level blockers are reported before
    # member-level ones, so LOAN_OVERDUE stays reachable (an overdue loan
    # always makes its member overdue); a version conflict is reported
    # before every blocker.
    store = _store(fake_world)
    book = _seed_book(store)

    # an overdue loan whose member also has another overdue loan
    m1 = _seed_member(store, full_name="One", email="one@example.com")
    c1 = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    overdue_loan = _seed_loan(
        store, m1.id, c1.id, book.id, issued_on=TODAY - timedelta(days=40)
    )
    c1b = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    _seed_loan(store, m1.id, c1b.id, book.id, issued_on=TODAY - timedelta(days=50))
    with pytest.raises(RuleViolation) as exc:
        service.renew(librarian, overdue_loan.id, expected_version=1)
    assert exc.value.code == "LOAN_OVERDUE"  # not MEMBER_HAS_OVERDUE

    # a fine loan held by a suspended member, with a waiting reservation
    m2 = _seed_member(
        store, full_name="Two", email="two@example.com", status=MemberStatus.SUSPENDED
    )
    c2 = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    fine_loan = _seed_loan(store, m2.id, c2.id, book.id)
    waiter = _seed_member(store, full_name="Waiter", email="waiter@example.com")
    _seed_reservation(store, book.id, member_id=waiter.id, status=ReservationStatus.WAITING)
    with pytest.raises(RuleViolation) as exc:
        service.renew(librarian, fine_loan.id, expected_version=1)
    assert exc.value.code == "BOOK_HAS_WAITING_RESERVATIONS"  # not MEMBER_NOT_ACTIVE

    with pytest.raises(Conflict) as exc:
        service.renew(librarian, fine_loan.id, expected_version=99)
    assert exc.value.code == "VERSION_CONFLICT"


def test_member_can_renew_own_loan(
    service: CirculationServiceImpl, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R11: a member renews their own loan.
    store = _store(fake_world)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    loan = _seed_loan(store, member.id, copy.id, book.id, issued_on=TODAY - timedelta(days=10))

    service.renew(_member_actor(member), loan.id, expected_version=1)

    assert store.loans[loan.id].current_version == 2
    assert store.loans[loan.id].due_date == DUE_AFTER_ISSUE


def test_member_renewing_another_members_loan_gives_not_found(
    service: CirculationServiceImpl, fake_world: dict[str, Any]
) -> None:
    # 4.15 / R11: another member's loan reads as NotFound (ids not revealed).
    store = _store(fake_world)
    owner = _seed_member(store)
    stranger = _seed_member(store, full_name="Stranger", email="stranger@example.com")
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    loan = _seed_loan(store, owner.id, copy.id, book.id)

    with pytest.raises(NotFound) as exc:
        service.renew(_member_actor(stranger), loan.id, expected_version=1)

    assert exc.value.code == "LOAN_NOT_FOUND"
    assert store.loans[loan.id].current_version == 1  # untouched


def test_renew_unknown_loan_gives_not_found(
    service: CirculationServiceImpl, librarian: Actor
) -> None:
    with pytest.raises(NotFound):
        service.renew(librarian, uuid4(), expected_version=1)


def test_renew_failure_publishes_nothing_and_rolls_back(
    service: CirculationServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.15: a blocked renewal commits nothing and publishes no event.
    store = _store(fake_world)
    captured = _capture(fake_world, LoanRenewed)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id, status=CopyStatus.ON_LOAN)
    loan = _seed_loan(store, member.id, copy.id, book.id)
    other = _seed_member(store, full_name="Waiter", email="waiter@example.com")
    _seed_reservation(store, book.id, member_id=other.id, status=ReservationStatus.WAITING)

    with pytest.raises(RuleViolation) as exc:
        service.renew(librarian, loan.id, expected_version=1)

    assert exc.value.code == "BOOK_HAS_WAITING_RESERVATIONS"
    assert store.loans[loan.id].current_version == 1  # untouched
    assert store.loans[loan.id].due_date == loan.due_date
    assert captured == []


# --------------------------------------------------------------------------- #
# lock order (member -> copy -> loan -> reservation where the ids are known)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("issue", ["member", "copy"]),
        ("issue_on_hold_shelf", ["member", "copy", "reservation"]),
        ("return_no_reservation", ["copy", "loan", "member", "reservation"]),
        ("return_with_reservation", ["copy", "loan", "member", "reservation"]),
        ("renew", ["member", "copy", "loan"]),
    ],
    ids=[
        "issue",
        "issue_on_hold_shelf",
        "return_no_reservation",
        "return_with_reservation",
        "renew",
    ],
)
def test_lock_order_follows_the_deterministic_sequence(
    scenario: str,
    expected: list[str],
    fake_world: dict[str, Any],
    librarian: Actor,
) -> None:
    # 4.15: the in-memory UoW records the order of the for-update locks. It
    # is member -> copy -> loan -> reservation wherever the ids are known up
    # front; return starts from a barcode (copy first, the member only once
    # the copy's loan reveals it), and renew re-locks the looked-up loan
    # last. A fixed order per use case is what avoids deadlocks.
    store = _store(fake_world)
    service, seen = _locking_service(fake_world)
    member = _seed_member(store)
    book = _seed_book(store)
    copy = _seed_copy(store, book.id)

    if scenario == "issue":
        service.issue(librarian, member.id, copy.barcode.value)
    elif scenario == "issue_on_hold_shelf":
        copy.status = CopyStatus.ON_HOLD_SHELF
        _seed_reservation(
            store, book.id, member_id=member.id, status=ReservationStatus.READY, copy_id=copy.id
        )
        service.issue(librarian, member.id, copy.barcode.value)
    elif scenario == "return_no_reservation":
        copy.status = CopyStatus.ON_LOAN
        _seed_loan(store, member.id, copy.id, book.id)
        service.return_copy(librarian, copy.barcode.value)
    elif scenario == "return_with_reservation":
        copy.status = CopyStatus.ON_LOAN
        _seed_loan(store, member.id, copy.id, book.id)
        waiter = _seed_member(store, full_name="Waiter", email="waiter@example.com")
        _seed_reservation(store, book.id, member_id=waiter.id, status=ReservationStatus.WAITING)
        service.return_copy(librarian, copy.barcode.value)
    else:  # renew
        copy.status = CopyStatus.ON_LOAN
        loan = _seed_loan(store, member.id, copy.id, book.id)
        service.renew(librarian, loan.id, expected_version=1)

    assert _lock_kinds(seen) == expected
