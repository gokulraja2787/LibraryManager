"""Unit tests for Loan and LoanVersion (plan section 4.5) - R1, R7."""

import dataclasses
import itertools
from datetime import date, timedelta
from uuid import uuid4

import pytest

from library_manager.domains.common import RuleViolation
from library_manager.domains.member import Loan, LoanVersionKind
from library_manager.domains.policy import LoanPolicy
from tests.builders import NOW, POLICY, TODAY, make_loan


def _renew(loan: Loan, *, today: date = TODAY, has_waiting: bool = False, policy=POLICY):  # type: ignore[no-untyped-def]
    return loan.renew(
        today=today,
        performed_by=uuid4(),
        created_at=NOW,
        policy=policy,
        has_waiting=has_waiting,
        version_id=uuid4(),
    )


def test_issue_sets_due_date_and_first_version() -> None:
    performed_by = uuid4()
    loan = Loan.issue(
        id=uuid4(),
        member_id=uuid4(),
        copy_id=uuid4(),
        book_id=uuid4(),
        issued_at=NOW,
        today=TODAY,
        performed_by=performed_by,
        policy=POLICY,
        version_id=uuid4(),
    )

    assert loan.due_date == TODAY + timedelta(days=31)
    assert loan.current_version == 1
    assert loan.returned_at is None
    assert loan.issued_at == NOW
    (version,) = loan.versions
    assert version.version_no == 1
    assert version.kind is LoanVersionKind.ISSUE
    assert version.due_date == loan.due_date
    assert version.performed_by == performed_by
    assert version.loan_id == loan.id
    assert version.created_at == NOW


def test_renew_adds_version_from_renewal_date_not_old_due_date() -> None:
    loan = make_loan()
    renewal_day = TODAY + timedelta(days=10)

    version = _renew(loan, today=renewal_day)

    assert version.version_no == 2
    assert version.kind is LoanVersionKind.RENEWAL
    assert version.due_date == renewal_day + timedelta(days=31)
    assert version.due_date != TODAY + timedelta(days=62)
    assert loan.due_date == version.due_date
    assert loan.current_version == 2
    assert loan.versions[-1] is version


def test_renew_records_actor_and_loan_id() -> None:
    loan = make_loan()
    actor = uuid4()
    version = loan.renew(
        today=TODAY,
        performed_by=actor,
        created_at=NOW,
        policy=POLICY,
        has_waiting=False,
        version_id=uuid4(),
    )
    assert version.performed_by == actor
    assert version.loan_id == loan.id
    assert version.created_at == NOW


def test_renew_leaves_earlier_versions_unchanged() -> None:
    loan = make_loan()
    snapshot = list(loan.versions)
    _renew(loan, today=TODAY + timedelta(days=5))
    assert loan.versions[0] == snapshot[0]
    assert len(loan.versions) == 2


def test_renewal_on_the_due_date_is_allowed() -> None:
    loan = make_loan()
    _renew(loan, today=loan.due_date)
    assert loan.current_version == 2


def test_renewal_the_day_after_due_date_is_refused() -> None:
    loan = make_loan()
    with pytest.raises(RuleViolation) as excinfo:
        _renew(loan, today=loan.due_date + timedelta(days=1))
    assert excinfo.value.code == "LOAN_OVERDUE"


def test_third_renewal_is_refused_and_loan_keeps_three_versions() -> None:
    loan = make_loan(renewals=2)
    assert len(loan.versions) == 3
    with pytest.raises(RuleViolation) as excinfo:
        _renew(loan)
    assert excinfo.value.code == "RENEWAL_LIMIT_REACHED"
    assert len(loan.versions) == 3
    assert loan.current_version == 3


def test_renewal_refused_when_reservation_is_waiting() -> None:
    loan = make_loan()
    with pytest.raises(RuleViolation) as excinfo:
        _renew(loan, has_waiting=True)
    assert excinfo.value.code == "BOOK_HAS_WAITING_RESERVATIONS"


def test_renewal_refused_when_returned() -> None:
    loan = make_loan(returned_at=NOW)
    with pytest.raises(RuleViolation) as excinfo:
        _renew(loan)
    assert excinfo.value.code == "LOAN_NOT_ACTIVE"


def test_refused_renewal_changes_nothing() -> None:
    loan = make_loan(renewals=2)
    before = dataclasses.replace(loan, versions=list(loan.versions))
    with pytest.raises(RuleViolation):
        _renew(loan)
    assert loan == before


def _loan_for(returned: bool, overdue: bool, at_limit: bool) -> Loan:
    loan = make_loan(renewals=2 if at_limit else 0, returned_at=NOW if returned else None)
    if overdue:
        loan.due_date = TODAY - timedelta(days=1)
    return loan


# (returned, overdue, at_limit, waiting)
_COMBINATIONS = list(itertools.product([False, True], repeat=4))


def _expected_blocker(returned: bool, overdue: bool, at_limit: bool, waiting: bool) -> str | None:
    if returned:
        return "LOAN_NOT_ACTIVE"
    if overdue:
        return "LOAN_OVERDUE"
    if at_limit:
        return "RENEWAL_LIMIT_REACHED"
    if waiting:
        return "BOOK_HAS_WAITING_RESERVATIONS"
    return None


@pytest.mark.parametrize(("returned", "overdue", "at_limit", "waiting"), _COMBINATIONS)
def test_blocker_priority_and_agreement_with_renew(
    returned: bool, overdue: bool, at_limit: bool, waiting: bool
) -> None:
    loan = _loan_for(returned, overdue, at_limit)
    expected = _expected_blocker(returned, overdue, at_limit, waiting)

    assert loan.renew_blocker(TODAY, POLICY, waiting) == expected

    if expected is None:
        _renew(loan, has_waiting=waiting)
        assert loan.current_version == 2
    else:
        with pytest.raises(RuleViolation) as excinfo:
            _renew(loan, has_waiting=waiting)
        assert excinfo.value.code == expected


def test_is_overdue_is_false_on_due_date_and_true_the_day_after() -> None:
    loan = make_loan()
    assert loan.is_overdue(loan.due_date) is False
    assert loan.is_overdue(loan.due_date + timedelta(days=1)) is True


def test_is_overdue_is_false_once_returned() -> None:
    loan = make_loan(returned_at=NOW)
    assert loan.is_overdue(loan.due_date + timedelta(days=30)) is False


def test_close_sets_returned_at() -> None:
    loan = make_loan()
    returned_at = NOW + timedelta(days=3)
    loan.close(returned_at)
    assert loan.returned_at == returned_at


def test_close_twice_raises_loan_not_active() -> None:
    loan = make_loan()
    loan.close(NOW)
    with pytest.raises(RuleViolation) as excinfo:
        loan.close(NOW + timedelta(hours=1))
    assert excinfo.value.code == "LOAN_NOT_ACTIVE"
    assert loan.returned_at == NOW


def test_custom_policy_changes_behaviour() -> None:
    policy = LoanPolicy(loan_period_days=7, max_renewals=1)
    loan = make_loan(policy=policy)
    assert loan.due_date == TODAY + timedelta(days=7)

    _renew(loan, policy=policy)
    assert loan.due_date == TODAY + timedelta(days=7)
    with pytest.raises(RuleViolation) as excinfo:
        _renew(loan, policy=policy)
    assert excinfo.value.code == "RENEWAL_LIMIT_REACHED"
