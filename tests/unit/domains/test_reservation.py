"""Unit tests for Reservation (plan section 4.6)."""

from datetime import timedelta
from uuid import uuid4

import pytest

from library_manager.domains.common import RuleViolation
from library_manager.domains.member import ReservationStatus
from tests.builders import NOW, POLICY, make_reservation

W, R, F, C, E = (
    ReservationStatus.WAITING,
    ReservationStatus.READY,
    ReservationStatus.FULFILLED,
    ReservationStatus.CANCELLED,
    ReservationStatus.EXPIRED,
)
INVALID = "INVALID_STATUS_TRANSITION"
NOT_OPEN = "RESERVATION_NOT_OPEN"


def _apply(reservation, action: str) -> None:  # type: ignore[no-untyped-def]
    match action:
        case "mark_ready":
            reservation.mark_ready(uuid4(), NOW, POLICY)
        case "fulfil":
            reservation.fulfil()
        case "cancel":
            reservation.cancel()
        case "expire":
            reservation.expire(NOW + timedelta(days=10))
        case _:
            raise AssertionError(action)


MATRIX: dict[tuple[ReservationStatus, str], ReservationStatus | str] = {
    (W, "mark_ready"): R,
    (W, "fulfil"): INVALID,
    (W, "cancel"): C,
    (W, "expire"): INVALID,
    (R, "mark_ready"): INVALID,
    (R, "fulfil"): F,
    (R, "cancel"): C,
    (R, "expire"): E,
    (F, "mark_ready"): INVALID,
    (F, "fulfil"): INVALID,
    (F, "cancel"): NOT_OPEN,
    (F, "expire"): INVALID,
    (C, "mark_ready"): INVALID,
    (C, "fulfil"): INVALID,
    (C, "cancel"): NOT_OPEN,
    (C, "expire"): INVALID,
    (E, "mark_ready"): INVALID,
    (E, "fulfil"): INVALID,
    (E, "cancel"): NOT_OPEN,
    (E, "expire"): INVALID,
}


def test_matrix_covers_every_status_and_action() -> None:
    assert len(MATRIX) == len(ReservationStatus) * 4


@pytest.mark.parametrize(("current", "action"), list(MATRIX))
def test_transition_matrix(current: ReservationStatus, action: str) -> None:
    expected = MATRIX[(current, action)]
    reservation = make_reservation(current)

    if isinstance(expected, ReservationStatus):
        _apply(reservation, action)
        assert reservation.status is expected
    else:
        with pytest.raises(RuleViolation) as excinfo:
            _apply(reservation, action)
        assert excinfo.value.code == expected
        assert reservation.status is current


def test_mark_ready_sets_copy_ready_at_and_pickup_deadline() -> None:
    reservation = make_reservation(W)
    copy_id = uuid4()

    reservation.mark_ready(copy_id, NOW, POLICY)

    assert reservation.copy_id == copy_id
    assert reservation.ready_at == NOW
    assert reservation.pickup_deadline == NOW + timedelta(days=3)


def test_expire_before_deadline_is_refused() -> None:
    reservation = make_reservation(R)
    assert reservation.pickup_deadline is not None
    with pytest.raises(RuleViolation) as excinfo:
        reservation.expire(reservation.pickup_deadline - timedelta(seconds=1))
    assert excinfo.value.code == INVALID
    assert reservation.status is R


@pytest.mark.parametrize("offset", [timedelta(0), timedelta(hours=1)])
def test_expire_at_or_after_deadline_works(offset: timedelta) -> None:
    reservation = make_reservation(R)
    assert reservation.pickup_deadline is not None
    reservation.expire(reservation.pickup_deadline + offset)
    assert reservation.status is E


def test_cancel_from_waiting_and_ready_works() -> None:
    for status in (W, R):
        reservation = make_reservation(status)
        reservation.cancel()
        assert reservation.status is C
