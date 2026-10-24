"""Loan policy: configurable limits and date arithmetic.

Values are injected from settings in the composition root; the defaults
mirror the approved design (31 days, 5 active loans, 2 renewals, 3 day
pickup window).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta


@dataclass(frozen=True)
class LoanPolicy:
    loan_period_days: int = 31
    max_active_loans: int = 5
    max_renewals: int = 2
    hold_pickup_days: int = 3

    def due_date_from(self, start: date) -> date:
        """Due date for a new issue or renewal starting on ``start``."""
        return start + timedelta(days=self.loan_period_days)

    def pickup_deadline_from(self, now: datetime) -> datetime:
        """Pickup deadline for a reservation that becomes ready at ``now``."""
        return now + timedelta(days=self.hold_pickup_days)
