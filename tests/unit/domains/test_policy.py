"""Unit tests for the loan policy in domains/policy.py (plan section 4.2)."""

from datetime import UTC, date, datetime

from library_manager.domains.policy import LoanPolicy


def test_due_date_from_default_is_31_days() -> None:
    assert LoanPolicy().due_date_from(date(2026, 1, 1)) == date(2026, 2, 1)


def test_due_date_from_month_boundary() -> None:
    assert LoanPolicy().due_date_from(date(2026, 1, 31)) == date(2026, 3, 3)


def test_due_date_from_year_boundary() -> None:
    assert LoanPolicy().due_date_from(date(2025, 12, 20)) == date(2026, 1, 20)


def test_due_date_from_leap_year_february() -> None:
    assert LoanPolicy().due_date_from(date(2028, 2, 28)) == date(2028, 3, 30)


def test_pickup_deadline_from_is_now_plus_3_days() -> None:
    now = datetime(2026, 10, 24, 7, 30, tzinfo=UTC)
    expected = datetime(2026, 10, 27, 7, 30, tzinfo=UTC)
    assert LoanPolicy().pickup_deadline_from(now) == expected


def test_policy_values_are_configurable() -> None:
    policy = LoanPolicy(
        loan_period_days=14, max_active_loans=3, max_renewals=1, hold_pickup_days=5
    )
    assert policy.loan_period_days == 14
    assert policy.max_active_loans == 3
    assert policy.max_renewals == 1
    assert policy.hold_pickup_days == 5
    assert policy.due_date_from(date(2026, 1, 1)) == date(2026, 1, 15)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    assert policy.pickup_deadline_from(now) == datetime(2026, 1, 6, tzinfo=UTC)
