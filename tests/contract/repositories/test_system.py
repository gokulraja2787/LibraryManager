"""Contract suite: system repositories (plan 4.10)."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest

from library_manager.domains.common import NotFound
from library_manager.domains.system import JobStatus, NotificationStatus
from tests.builders import NOW, TODAY, make_notification_entry


def test_notification_get_not_found(uow_factory) -> None:
    with uow_factory() as uow:
        with pytest.raises(NotFound):
            uow.notifications.get(uuid4())


def test_try_claim_returns_true_once_then_false(uow_factory, seed) -> None:
    entry = make_notification_entry()
    with uow_factory() as uow:
        assert uow.notifications.try_claim(entry) is True
    with uow_factory() as uow:
        assert uow.notifications.try_claim(make_notification_entry()) is False


def test_mark_updates_status(uow_factory, seed) -> None:
    seed.notification()
    with uow_factory() as uow:
        uow.notifications.mark("overdue:abc:2026-10-24", NotificationStatus.SENT, NOW)
    assert seed.store.notifications["overdue:abc:2026-10-24"].status is NotificationStatus.SENT


def test_try_start_returns_none_for_same_job_date(uow_factory) -> None:
    with uow_factory() as uow:
        first = uow.job_runs.try_start("overdue_reminders", TODAY, NOW)
    assert first is not None
    with uow_factory() as uow:
        second = uow.job_runs.try_start("overdue_reminders", TODAY, NOW)
    assert second is None
    with uow_factory() as uow:
        # a different run_date is allowed
        assert (
            uow.job_runs.try_start("overdue_reminders", TODAY + timedelta(days=1), NOW) is not None
        )


def test_failed_run_can_be_retried_same_date(uow_factory) -> None:
    """A FAILED run for a date can be retried (05-plan section 7, item 6)."""
    with uow_factory() as uow:
        run = uow.job_runs.try_start("overdue_reminders", TODAY, NOW)
        uow.job_runs.finish(run, JobStatus.FAILED, {}, NOW)
    with uow_factory() as uow:
        retried = uow.job_runs.try_start("overdue_reminders", TODAY, NOW)
    assert retried is not None


def test_finish_sets_status_and_stats(uow_factory) -> None:
    with uow_factory() as uow:
        run = uow.job_runs.try_start("overdue_reminders", TODAY, NOW)
        uow.job_runs.finish(run, JobStatus.SUCCEEDED, {"sent": 3, "skipped_duplicates": 1}, NOW)
    assert run.status is JobStatus.SUCCEEDED
    assert run.stats == {"sent": 3, "skipped_duplicates": 1}
    assert run.finished_at == NOW
