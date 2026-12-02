"""Unit tests for BookCopy (plan section 4.3) - R4, R9."""

from uuid import uuid4

import pytest

from library_manager.domains.common import Barcode, RuleViolation
from library_manager.domains.inventory import BookCopy, CopyStatus
from tests.builders import TODAY, make_book_copy

A, L, H, X, W = (
    CopyStatus.AVAILABLE,
    CopyStatus.ON_LOAN,
    CopyStatus.ON_HOLD_SHELF,
    CopyStatus.LOST,
    CopyStatus.WITHDRAWN,
)
INVALID = "INVALID_STATUS_TRANSITION"
NOT_WITHDRAWABLE = "COPY_NOT_WITHDRAWABLE"


def _apply(copy, action: str) -> None:  # type: ignore[no-untyped-def]
    match action:
        case "mark_on_loan":
            copy.mark_on_loan()
        case "return_no_hold":
            copy.mark_returned(hold=False)
        case "return_hold":
            copy.mark_returned(hold=True)
        case "release_hold":
            copy.release_hold()
        case "to_withdrawn":
            copy.change_status(W)
        case "to_lost":
            copy.change_status(X)
        case "to_found":
            copy.change_status(A)
        case "to_on_loan":
            copy.change_status(L)
        case "to_hold_shelf":
            copy.change_status(H)
        case _:
            raise AssertionError(action)


# (current status, action) -> resulting status, or an error code string.
MATRIX: dict[tuple[CopyStatus, str], CopyStatus | str] = {
    # AVAILABLE
    (A, "mark_on_loan"): L,
    (A, "return_no_hold"): INVALID,
    (A, "return_hold"): INVALID,
    (A, "release_hold"): INVALID,
    (A, "to_withdrawn"): W,
    (A, "to_lost"): INVALID,
    (A, "to_found"): INVALID,
    (A, "to_on_loan"): INVALID,
    (A, "to_hold_shelf"): INVALID,
    # ON_LOAN
    (L, "mark_on_loan"): INVALID,
    (L, "return_no_hold"): A,
    (L, "return_hold"): H,
    (L, "release_hold"): INVALID,
    (L, "to_withdrawn"): NOT_WITHDRAWABLE,
    (L, "to_lost"): X,
    (L, "to_found"): INVALID,
    (L, "to_on_loan"): INVALID,
    (L, "to_hold_shelf"): INVALID,
    # ON_HOLD_SHELF
    (H, "mark_on_loan"): L,
    (H, "return_no_hold"): INVALID,
    (H, "return_hold"): INVALID,
    (H, "release_hold"): A,
    (H, "to_withdrawn"): NOT_WITHDRAWABLE,
    (H, "to_lost"): INVALID,
    (H, "to_found"): INVALID,
    (H, "to_on_loan"): INVALID,
    (H, "to_hold_shelf"): INVALID,
    # LOST
    (X, "mark_on_loan"): INVALID,
    (X, "return_no_hold"): INVALID,
    (X, "return_hold"): INVALID,
    (X, "release_hold"): INVALID,
    (X, "to_withdrawn"): NOT_WITHDRAWABLE,
    (X, "to_lost"): INVALID,
    (X, "to_found"): A,
    (X, "to_on_loan"): INVALID,
    (X, "to_hold_shelf"): INVALID,
    # WITHDRAWN (terminal)
    (W, "mark_on_loan"): INVALID,
    (W, "return_no_hold"): INVALID,
    (W, "return_hold"): INVALID,
    (W, "release_hold"): INVALID,
    (W, "to_withdrawn"): NOT_WITHDRAWABLE,
    (W, "to_lost"): INVALID,
    (W, "to_found"): INVALID,
    (W, "to_on_loan"): INVALID,
    (W, "to_hold_shelf"): INVALID,
}


def test_matrix_covers_every_status_and_action() -> None:
    actions = {action for _, action in MATRIX}
    assert len(actions) == 9
    assert len(MATRIX) == len(CopyStatus) * len(actions)


@pytest.mark.parametrize(("current", "action"), list(MATRIX))
def test_transition_matrix(current: CopyStatus, action: str) -> None:
    expected = MATRIX[(current, action)]
    copy = make_book_copy(current)

    if isinstance(expected, CopyStatus):
        _apply(copy, action)
        assert copy.status is expected
    else:
        with pytest.raises(RuleViolation) as excinfo:
            _apply(copy, action)
        assert excinfo.value.code == expected
        assert copy.status is current  # a refused transition leaves the copy untouched


def test_new_copy_is_available_by_default() -> None:
    copy = BookCopy(
        id=uuid4(), book_id=uuid4(), barcode=Barcode("BC-0002"), acquired_on=TODAY
    )
    assert copy.status is CopyStatus.AVAILABLE
