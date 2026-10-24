"""Contract suite: member-module repositories (plan 4.10)."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest

from library_manager.domains.common import Conflict, NotFound
from library_manager.domains.member import ContactChangeStatus, ReservationStatus
from tests.builders import NOW, make_contact_change_request


def test_member_get_not_found(uow_factory) -> None:
    with uow_factory() as uow:
        with pytest.raises(NotFound):
            uow.members.get(uuid4())


def test_member_get_by_user_id(uow_factory, seed) -> None:
    member = seed.member()
    with uow_factory() as uow:
        assert uow.members.get_by_user_id(member.user_id).id == member.id
        with pytest.raises(NotFound):
            uow.members.get_by_user_id(uuid4())


def test_member_add_then_get(uow_factory, seed) -> None:
    member = seed.member()
    with uow_factory() as uow:
        assert uow.members.get(member.id).membership_no == member.membership_no


def test_next_membership_no_is_increasing(uow_factory) -> None:
    with uow_factory() as uow:
        first = uow.members.next_membership_no()
        second = uow.members.next_membership_no()
        assert first < second


def test_one_pending_contact_change_per_member(uow_factory, seed) -> None:
    member = seed.member()
    with uow_factory() as uow:
        uow.contact_changes.add(make_contact_change_request(member=member))
    with pytest.raises(Conflict) as exc:
        with uow_factory() as uow:
            uow.contact_changes.add(make_contact_change_request(member=member))
    assert exc.value.code == "CONTACT_CHANGE_PENDING"


def test_pending_for_member_finds_only_pending(uow_factory, seed) -> None:
    member = seed.member()
    req = make_contact_change_request(member=member)
    with uow_factory() as uow:
        uow.contact_changes.add(req)
    req.status = ContactChangeStatus.APPROVED
    with uow_factory() as uow:
        assert uow.contact_changes.find_pending_for_member(member.id) is None


def test_one_open_reservation_per_member_book(uow_factory, seed) -> None:
    member = seed.member()
    book = seed.book()
    seed.reservation(member_id=member.id, book_id=book.id, status=ReservationStatus.WAITING)
    with pytest.raises(Conflict) as exc:
        with uow_factory() as uow:
            from tests.builders import make_reservation

            uow.reservations.add(
                make_reservation(
                    member_id=member.id, book_id=book.id, status=ReservationStatus.WAITING
                )
            )
    assert exc.value.code == "DUPLICATE_RESERVATION"


def test_closed_reservation_allows_a_new_open_one(uow_factory, seed) -> None:
    member = seed.member()
    book = seed.book()
    from tests.builders import make_reservation

    seed.reservation(member_id=member.id, book_id=book.id, status=ReservationStatus.CANCELLED)
    with uow_factory() as uow:
        uow.reservations.add(
            make_reservation(member_id=member.id, book_id=book.id, status=ReservationStatus.WAITING)
        )


def test_one_active_loan_per_copy(uow_factory, seed) -> None:
    book = seed.book()
    copy = seed.copy(book_id=book.id)
    from tests.builders import make_loan

    seed.loan(copy_id=copy.id, book_id=book.id)
    with pytest.raises(Conflict) as exc:
        with uow_factory() as uow:
            uow.loans.add(make_loan(copy_id=copy.id, book_id=book.id))
    assert exc.value.code == "COPY_NOT_AVAILABLE"


def test_next_waiting_returns_oldest(uow_factory, seed) -> None:
    from tests.builders import make_reservation

    book = seed.book()
    first = make_reservation(book_id=book.id, status=ReservationStatus.WAITING, reserved_at=NOW)
    second = make_reservation(
        book_id=book.id, status=ReservationStatus.WAITING, reserved_at=NOW + timedelta(days=1)
    )
    seed.reservation(
        id=first.id,
        member_id=first.member_id,
        book_id=book.id,
        status=ReservationStatus.WAITING,
        reserved_at=NOW,
    )
    seed.reservation(
        id=second.id,
        member_id=second.member_id,
        book_id=book.id,
        status=ReservationStatus.WAITING,
        reserved_at=NOW + timedelta(days=1),
    )
    with uow_factory() as uow:
        assert uow.reservations.next_waiting_for_update(book.id).id == first.id
        assert uow.reservations.has_waiting(book.id) is True


def test_loans_keep_versions_in_order_and_count_active(uow_factory, seed) -> None:
    book = seed.book()
    copy = seed.copy(book_id=book.id)
    member = seed.member()
    loan = seed.loan(renewals=2, copy_id=copy.id, book_id=book.id, member_id=member.id)
    with uow_factory() as uow:
        got = uow.loans.get(loan.id)
        assert [v.version_no for v in got.versions] == [1, 2, 3]
        assert uow.loans.count_active(member.id) == 1
        assert uow.loans.find_active_by_copy(copy.id).id == loan.id
