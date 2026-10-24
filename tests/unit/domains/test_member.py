"""Unit tests for Member and ContactChanges (plan section 4.4) - R3, R12."""

import dataclasses

import pytest

from library_manager.domains.common import Email, Phone, RuleViolation
from library_manager.domains.member import UNSET, ContactChanges, Member, MemberStatus
from tests.builders import make_member


@pytest.mark.parametrize("status", [MemberStatus.SUSPENDED, MemberStatus.CLOSED])
def test_ensure_can_borrow_rejects_inactive_member(status: MemberStatus) -> None:
    with pytest.raises(RuleViolation) as excinfo:
        make_member(status).ensure_can_borrow()
    assert excinfo.value.code == "MEMBER_NOT_ACTIVE"


def test_ensure_can_borrow_passes_for_active_member() -> None:
    make_member(MemberStatus.ACTIVE).ensure_can_borrow()


@pytest.mark.parametrize("active_loans", [1, 5])
def test_closing_with_active_loans_is_refused(active_loans: int) -> None:
    member = make_member()
    with pytest.raises(RuleViolation) as excinfo:
        member.change_status(MemberStatus.CLOSED, active_loans)
    assert excinfo.value.code == "MEMBER_HAS_ACTIVE_LOANS"
    assert member.status is MemberStatus.ACTIVE


def test_closing_without_active_loans_works() -> None:
    member = make_member()
    member.change_status(MemberStatus.CLOSED, 0)
    assert member.status is MemberStatus.CLOSED


@pytest.mark.parametrize("target", [MemberStatus.SUSPENDED, MemberStatus.ACTIVE])
def test_suspending_and_reactivating_do_not_depend_on_loans(target: MemberStatus) -> None:
    member = make_member()
    member.change_status(target, 3)
    assert member.status is target


def test_update_contact_changes_only_given_fields() -> None:
    member = make_member()
    before = dataclasses.replace(member)

    member.update_contact(ContactChanges(phone=Phone("+449876543210")))

    assert member.phone == Phone("+449876543210")
    assert member.email == before.email
    assert member.address == before.address
    assert member.full_name == before.full_name


def test_update_contact_can_change_all_fields() -> None:
    member = make_member()
    member.update_contact(
        ContactChanges(email=Email("new@example.com"), phone=Phone("+15551234567"), address="X")
    )
    assert (member.email, member.phone, member.address) == (
        Email("new@example.com"),
        Phone("+15551234567"),
        "X",
    )


def test_update_contact_can_clear_optional_fields() -> None:
    member = make_member()
    member.update_contact(ContactChanges(phone=None, address=None))
    assert member.phone is None
    assert member.address is None
    assert member.email == Email("ada@example.com")


def test_update_contact_with_nothing_set_changes_nothing() -> None:
    member = make_member()
    before = dataclasses.replace(member)
    member.update_contact(ContactChanges())
    assert member == before


def test_member_has_no_way_to_change_the_name() -> None:
    """R12a: neither ContactChanges nor Member.update_contact can touch full_name."""
    assert "full_name" not in {f.name for f in dataclasses.fields(ContactChanges)}
    assert not hasattr(Member, "rename")


def test_contact_changes_default_to_unset() -> None:
    changes = ContactChanges()
    assert changes.email is UNSET
    assert changes.phone is UNSET
    assert changes.address is UNSET
    assert changes.pairs() == ()


def test_contact_changes_pairs_include_cleared_fields_as_none() -> None:
    changes = ContactChanges(email=Email("n@example.com"), phone=None)
    assert changes.pairs() == (("email", "n@example.com"), ("phone", None))


def test_contact_changes_pairs_render_phone_value() -> None:
    assert ContactChanges(phone=Phone("+15551234567"), address="X").pairs() == (
        ("phone", "+15551234567"),
        ("address", "X"),
    )


def test_unset_has_readable_repr() -> None:
    assert repr(UNSET) == "UNSET"


def test_email_cannot_be_cleared() -> None:
    with pytest.raises(RuleViolation) as excinfo:
        ContactChanges(email=None)  # type: ignore[arg-type]
    assert excinfo.value.code == "VALIDATION_ERROR"
