"""Unit tests for ContactChangeRequest (plan section 4.7) - R12."""

from datetime import timedelta
from uuid import uuid4

import pytest

from library_manager.domains.common import Email, Phone, RuleViolation
from library_manager.domains.member import (
    ContactChangeRequest,
    ContactChanges,
    ContactChangeStatus,
)
from tests.builders import NOW, make_contact_change_request, make_member

LATER = NOW + timedelta(hours=2)


def test_submit_stores_only_changed_fields_and_previous_values() -> None:
    member = make_member(address="Old Street", phone=Phone("+441234567890"))
    changes = ContactChanges(address="New Street", phone=Phone("+441234567890"))

    request = ContactChangeRequest.submit(id=uuid4(), member=member, changes=changes, now=NOW)

    assert request.proposed == ContactChanges(address="New Street")
    assert request.previous == ContactChanges(address="Old Street")
    assert request.status is ContactChangeStatus.PENDING
    assert request.member_id == member.id
    assert request.requested_at == NOW
    assert request.decided_by is None
    assert request.decided_at is None
    assert request.decision_reason is None


def test_submit_records_previous_none_when_clearing_a_field() -> None:
    member = make_member(address="Old Street")
    request = make_contact_change_request(member, ContactChanges(address=None))
    assert request.proposed == ContactChanges(address=None)
    assert request.previous == ContactChanges(address="Old Street")


def test_submit_a_new_value_for_a_previously_empty_field() -> None:
    member = make_member(address=None)
    request = make_contact_change_request(member, ContactChanges(address="New"))
    assert request.proposed == ContactChanges(address="New")
    assert request.previous == ContactChanges(address=None)


def test_submit_email_change() -> None:
    member = make_member(email=Email("old@example.com"))
    request = make_contact_change_request(member, ContactChanges(email=Email("new@example.com")))
    assert request.proposed == ContactChanges(email=Email("new@example.com"))
    assert request.previous == ContactChanges(email=Email("old@example.com"))


def test_submit_with_values_equal_to_current_raises_no_changes() -> None:
    member = make_member()
    changes = ContactChanges(email=member.email, phone=member.phone, address=member.address)
    with pytest.raises(RuleViolation) as excinfo:
        ContactChangeRequest.submit(id=uuid4(), member=member, changes=changes, now=NOW)
    assert excinfo.value.code == "NO_CHANGES"


def test_submit_with_empty_changes_raises_no_changes() -> None:
    with pytest.raises(RuleViolation) as excinfo:
        ContactChangeRequest.submit(
            id=uuid4(), member=make_member(), changes=ContactChanges(), now=NOW
        )
    assert excinfo.value.code == "NO_CHANGES"


def test_approve_returns_changes_and_records_decision() -> None:
    request = make_contact_change_request(changes=ContactChanges(address="New Street"))
    librarian = uuid4()

    applied = request.approve(librarian, LATER)

    assert applied == ContactChanges(address="New Street")
    assert request.status is ContactChangeStatus.APPROVED
    assert request.decided_by == librarian
    assert request.decided_at == LATER


def test_reject_records_decision_and_reason() -> None:
    request = make_contact_change_request()
    librarian = uuid4()

    request.reject(librarian, LATER, "Cannot verify address")

    assert request.status is ContactChangeStatus.REJECTED
    assert request.decided_by == librarian
    assert request.decided_at == LATER
    assert request.decision_reason == "Cannot verify address"


@pytest.mark.parametrize("reason", ["", "   ", "\n\t"])
def test_reject_requires_a_non_empty_reason(reason: str) -> None:
    request = make_contact_change_request()
    with pytest.raises(RuleViolation) as excinfo:
        request.reject(uuid4(), LATER, reason)
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert request.status is ContactChangeStatus.PENDING


def test_cancel_marks_cancelled() -> None:
    request = make_contact_change_request()
    request.cancel(LATER)
    assert request.status is ContactChangeStatus.CANCELLED
    assert request.decided_at == LATER
    assert request.decided_by is None


def _decide(request: ContactChangeRequest, how: str) -> None:
    match how:
        case "approve":
            request.approve(uuid4(), LATER)
        case "reject":
            request.reject(uuid4(), LATER, "reason")
        case "cancel":
            request.cancel(LATER)


@pytest.mark.parametrize("first", ["approve", "reject", "cancel"])
@pytest.mark.parametrize("second", ["approve", "reject", "cancel"])
def test_decided_request_cannot_be_decided_again(first: str, second: str) -> None:
    request = make_contact_change_request()
    _decide(request, first)
    status = request.status

    with pytest.raises(RuleViolation) as excinfo:
        _decide(request, second)

    assert excinfo.value.code == "CONTACT_CHANGE_NOT_PENDING"
    assert request.status is status
