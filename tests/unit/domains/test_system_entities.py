"""Unit tests for Book, UserAccount, NotificationLogEntry and JobRun."""

from datetime import timedelta

import pytest

from library_manager.domains.common import RuleViolation
from library_manager.domains.system import JobStatus, NotificationStatus
from tests.builders import (
    NOW,
    make_book,
    make_job_run,
    make_notification_entry,
    make_user_account,
)


def test_new_book_is_not_archived() -> None:
    assert make_book().is_archived is False


def test_archive_marks_book_archived() -> None:
    book = make_book()
    book.archive()
    assert book.is_archived is True


def test_archive_is_idempotent() -> None:
    book = make_book()
    book.archive()
    book.archive()
    assert book.is_archived is True


def test_user_account_is_active_by_default() -> None:
    assert make_user_account().is_active is True


def test_deactivate_and_activate() -> None:
    account = make_user_account()
    account.deactivate()
    assert account.is_active is False
    account.activate()
    assert account.is_active is True


def test_mark_sent_sets_status_time_and_counts_attempt() -> None:
    entry = make_notification_entry()

    entry.mark_sent(NOW)

    assert entry.status is NotificationStatus.SENT
    assert entry.sent_at == NOW
    assert entry.attempts == 1
    assert entry.error is None


def test_mark_failed_records_error_and_increments_attempts() -> None:
    entry = make_notification_entry()

    entry.mark_failed("SMTP down")
    entry.mark_failed("SMTP still down")

    assert entry.status is NotificationStatus.FAILED
    assert entry.error == "SMTP still down"
    assert entry.attempts == 2
    assert entry.sent_at is None


def test_resend_success_after_failure_clears_error() -> None:
    entry = make_notification_entry()
    entry.mark_failed("SMTP down")

    entry.mark_sent(NOW)

    assert entry.status is NotificationStatus.SENT
    assert entry.error is None
    assert entry.attempts == 2


@pytest.mark.parametrize("status", [JobStatus.SUCCEEDED, JobStatus.FAILED])
def test_finish_running_job(status: JobStatus) -> None:
    run = make_job_run()
    finished = NOW + timedelta(seconds=5)

    run.finish(status, {"sent": 3, "skipped_duplicates": 1}, finished)

    assert run.status is status
    assert run.finished_at == finished
    assert run.stats == {"sent": 3, "skipped_duplicates": 1}


def test_finish_copies_the_stats_mapping() -> None:
    run = make_job_run()
    stats = {"sent": 1}
    run.finish(JobStatus.SUCCEEDED, stats, NOW)
    stats["sent"] = 99
    assert run.stats == {"sent": 1}


@pytest.mark.parametrize("status", [JobStatus.SUCCEEDED, JobStatus.FAILED])
def test_finish_twice_is_refused(status: JobStatus) -> None:
    run = make_job_run(status)
    with pytest.raises(RuleViolation) as excinfo:
        run.finish(JobStatus.SUCCEEDED, {}, NOW)
    assert excinfo.value.code == "INVALID_STATUS_TRANSITION"
    assert run.status is status
