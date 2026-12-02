"""Unit tests for ContactChangeServiceImpl (05-implementation-plan section 4.14) - R12."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from library_manager.domains.auth import AuthSession
from library_manager.domains.common import (
    Conflict,
    Email,
    Forbidden,
    NotFound,
    Role,
    RuleViolation,
)
from library_manager.domains.member import (
    UNSET,
    ContactChangeStatus,
    Member,
)
from library_manager.dto.app.member import ContactChangeCommand
from library_manager.dto.common import Actor
from library_manager.events.member import ContactChangeDecided
from library_manager.service.impl.member.contact_changes import ContactChangeServiceImpl
from tests.builders import (
    make_auth_session,
    make_contact_change_request,
    make_member,
    make_user_account,
)
from tests.fakes.in_memory import make_fake_world

NOW = datetime(2026, 10, 24, 10, 0, tzinfo=UTC)


@pytest.fixture
def fake_world() -> dict[str, Any]:
    return make_fake_world(now=NOW)


@pytest.fixture
def service(fake_world: dict[str, Any]) -> ContactChangeServiceImpl:
    return ContactChangeServiceImpl(
        uow_factory=fake_world["uow"], clock=fake_world["clock"], ids=fake_world["ids"]
    )


@pytest.fixture
def store(fake_world: dict[str, Any]) -> Any:
    return fake_world["store"]


@pytest.fixture
def librarian() -> Actor:
    return Actor(user_id=uuid4(), role=Role.LIBRARIAN, member_id=None, session_id=uuid4())


def _seed_member_and_account(store: Any, **kw: Any) -> Member:
    """A committed member with their login account (the normal pair after enrol)."""
    member = make_member(**kw)
    store.members[member.id] = member
    store.accounts[member.user_id] = make_user_account(id=member.user_id, email=member.email)
    return member


def _seed_session(store: Any, user_id: UUID, **kw: Any) -> AuthSession:
    session = make_auth_session(user_id=user_id, **kw)
    store.sessions[session.id] = session
    return session


def _member_actor(member: Member) -> Actor:
    """An authenticated member actor: user and member ids come from the stored pair."""
    return Actor(user_id=member.user_id, role=Role.MEMBER, member_id=member.id, session_id=uuid4())


def _capture_events(fake_world: dict[str, Any]) -> list[ContactChangeDecided]:
    """A handler that records every ``ContactChangeDecided`` the bus publishes."""
    captured: list[ContactChangeDecided] = []
    fake_world["bus"].subscribe(ContactChangeDecided, captured.append)
    return captured


# --------------------------------------------------------------------------- #
# submit
# --------------------------------------------------------------------------- #


def test_submit_records_a_pending_request_with_only_changed_fields(
    service: ContactChangeServiceImpl, store: Any, fake_world: dict[str, Any]
) -> None:
    # 4.14: a member submits for self; only the changed fields are kept in the
    # request and nothing is applied until a librarian approves (R12).
    member = _seed_member_and_account(store)
    captured = _capture_events(fake_world)

    request_id = service.submit(
        _member_actor(member),
        ContactChangeCommand(email="new@example.com", address="2 Engine Street"),
    )

    request = store.contact_changes[request_id]
    assert request.status is ContactChangeStatus.PENDING
    assert request.member_id == member.id
    assert request.requested_at == NOW
    assert request.proposed.email == Email("new@example.com")
    assert request.proposed.phone is UNSET  # not part of the change
    assert request.proposed.address == "2 Engine Street"
    assert request.previous.email == Email("ada@example.com")
    assert request.previous.phone is UNSET
    assert request.previous.address == "1 Analytical Way"
    assert store.members[member.id].email == Email("ada@example.com")  # nothing applied yet
    assert store.members[member.id].version == 1
    assert captured == []  # no event until a librarian decides


def test_submit_lowercases_email_and_treats_blank_fields_as_unset(
    service: ContactChangeServiceImpl, store: Any
) -> None:
    member = _seed_member_and_account(store)

    request_id = service.submit(
        _member_actor(member),
        ContactChangeCommand(email="New-Ada@Example.COM", phone="", address="   "),
    )

    request = store.contact_changes[request_id]
    assert request.proposed.email == Email("new-ada@example.com")  # lower-cased
    assert request.proposed.phone is UNSET  # blank means not provided
    assert request.proposed.address is UNSET


def test_submit_by_librarian_is_forbidden(
    service: ContactChangeServiceImpl, librarian: Actor, store: Any
) -> None:
    # 4.14: a member submits for self only; a librarian gets Forbidden.
    with pytest.raises(Forbidden) as exc:
        service.submit(librarian, ContactChangeCommand(email="new@example.com"))
    assert exc.value.code == "FORBIDDEN"
    assert store.contact_changes == {}  # nothing was staged


def test_submit_by_member_actor_without_member_id_is_forbidden(
    service: ContactChangeServiceImpl, store: Any
) -> None:
    member = _seed_member_and_account(store)
    actor = Actor(user_id=member.user_id, role=Role.MEMBER, member_id=None, session_id=uuid4())

    with pytest.raises(Forbidden) as exc:
        service.submit(actor, ContactChangeCommand(email="new@example.com"))
    assert exc.value.code == "FORBIDDEN"
    assert store.contact_changes == {}


@pytest.mark.parametrize(
    "cmd",
    [
        ContactChangeCommand(),  # all None
        ContactChangeCommand(email="", phone="", address=""),  # all empty
        ContactChangeCommand(email="  ", phone="\t", address="   "),  # all whitespace
    ],
    ids=["all_none", "all_empty", "all_whitespace"],
)
def test_submit_with_no_fields_raises_empty_change_request(
    service: ContactChangeServiceImpl, store: Any, cmd: ContactChangeCommand
) -> None:
    # A request with no field to change is malformed (422), not a conflict.
    member = _seed_member_and_account(store)

    with pytest.raises(RuleViolation) as exc:
        service.submit(_member_actor(member), cmd)
    assert exc.value.code == "EMPTY_CHANGE_REQUEST"
    assert store.contact_changes == {}


@pytest.mark.parametrize(
    "overrides",
    [{"email": "not-an-email"}, {"phone": "012345"}],
    ids=["bad_email", "bad_phone"],
)
def test_submit_with_invalid_fields_raises_validation_error(
    service: ContactChangeServiceImpl, store: Any, overrides: dict[str, Any]
) -> None:
    member = _seed_member_and_account(store)

    with pytest.raises(RuleViolation) as exc:
        service.submit(_member_actor(member), ContactChangeCommand(**overrides))
    assert exc.value.code == "VALIDATION_ERROR"
    assert store.contact_changes == {}


def test_submit_second_pending_request_raises_conflict(
    service: ContactChangeServiceImpl, store: Any
) -> None:
    # 4.14: one pending request per member.
    member = _seed_member_and_account(store)
    actor = _member_actor(member)
    first_id = service.submit(actor, ContactChangeCommand(email="one@example.com"))

    with pytest.raises(Conflict) as exc:
        service.submit(actor, ContactChangeCommand(phone="+44999888777"))
    assert exc.value.code == "CONTACT_CHANGE_PENDING"
    assert list(store.contact_changes) == [first_id]
    assert store.contact_changes[first_id].status is ContactChangeStatus.PENDING


def test_submit_after_cancellation_is_allowed(
    service: ContactChangeServiceImpl, store: Any
) -> None:
    # 4.14: after a member cancels their pending request, a new one is allowed.
    member = _seed_member_and_account(store)
    actor = _member_actor(member)
    first_id = service.submit(actor, ContactChangeCommand(email="one@example.com"))
    service.cancel(actor, first_id)

    second_id = service.submit(actor, ContactChangeCommand(phone="+44999888777"))

    assert first_id != second_id
    assert store.contact_changes[first_id].status is ContactChangeStatus.CANCELLED
    assert store.contact_changes[second_id].status is ContactChangeStatus.PENDING


def test_submit_after_decision_is_allowed(
    service: ContactChangeServiceImpl, store: Any, librarian: Actor
) -> None:
    # A request that has already been decided (no longer pending) does not block a new one.
    member = _seed_member_and_account(store)
    actor = _member_actor(member)
    first_id = service.submit(actor, ContactChangeCommand(email="one@example.com"))
    service.reject(librarian, first_id, "not needed")

    second_id = service.submit(actor, ContactChangeCommand(phone="+44999888777"))

    assert store.contact_changes[first_id].status is ContactChangeStatus.REJECTED
    assert store.contact_changes[second_id].status is ContactChangeStatus.PENDING


@pytest.mark.parametrize(
    "cmd",
    [
        ContactChangeCommand(email="ada@example.com"),  # same as current
        ContactChangeCommand(email="ADA@EXAMPLE.COM"),  # same after lower-casing
        ContactChangeCommand(phone="+441234567890", address="1 Analytical Way"),  # all current
    ],
    ids=["same_email", "same_email_uppercase", "same_phone_and_address"],
)
def test_submit_with_no_actual_change_raises_no_changes(
    service: ContactChangeServiceImpl, store: Any, cmd: ContactChangeCommand
) -> None:
    # 4.7/4.14: a request that changes nothing is refused and nothing is stored.
    member = _seed_member_and_account(store)

    with pytest.raises(RuleViolation) as exc:
        service.submit(_member_actor(member), cmd)
    assert exc.value.code == "NO_CHANGES"
    assert store.contact_changes == {}


def test_submit_for_unknown_member_raises_not_found(
    service: ContactChangeServiceImpl, store: Any
) -> None:
    actor = Actor(user_id=uuid4(), role=Role.MEMBER, member_id=uuid4(), session_id=uuid4())

    with pytest.raises(NotFound) as exc:
        service.submit(actor, ContactChangeCommand(email="new@example.com"))
    assert exc.value.code == "NOT_FOUND"
    assert store.contact_changes == {}


# --------------------------------------------------------------------------- #
# cancel
# --------------------------------------------------------------------------- #


def test_cancel_sets_cancelled_and_touches_nothing_else(
    service: ContactChangeServiceImpl, store: Any, fake_world: dict[str, Any]
) -> None:
    member = _seed_member_and_account(store)
    session = _seed_session(store, member.user_id)
    actor = _member_actor(member)
    captured = _capture_events(fake_world)
    request_id = service.submit(actor, ContactChangeCommand(address="2 Engine Street"))

    service.cancel(actor, request_id)

    request = store.contact_changes[request_id]
    assert request.status is ContactChangeStatus.CANCELLED
    assert request.decided_at == NOW
    assert request.decided_by is None  # the member's own cancellation, not a decision
    assert store.members[member.id].version == 1  # the member is untouched
    assert store.members[member.id].address == "1 Analytical Way"
    assert session.revoked_at is None
    assert captured == []  # no event on a self-cancellation


def test_cancel_by_librarian_is_forbidden(
    service: ContactChangeServiceImpl, store: Any, librarian: Actor
) -> None:
    member = _seed_member_and_account(store)
    request = make_contact_change_request(member=member)
    store.contact_changes[request.id] = request

    with pytest.raises(Forbidden) as exc:
        service.cancel(librarian, request.id)
    assert exc.value.code == "FORBIDDEN"
    assert store.contact_changes[request.id].status is ContactChangeStatus.PENDING


def test_cancel_by_member_actor_without_member_id_is_forbidden(
    service: ContactChangeServiceImpl, store: Any
) -> None:
    member = _seed_member_and_account(store)
    request = make_contact_change_request(member=member)
    store.contact_changes[request.id] = request
    actor = Actor(user_id=member.user_id, role=Role.MEMBER, member_id=None, session_id=uuid4())

    with pytest.raises(Forbidden) as exc:
        service.cancel(actor, request.id)
    assert exc.value.code == "FORBIDDEN"
    assert store.contact_changes[request.id].status is ContactChangeStatus.PENDING


def test_cancel_another_members_request_raises_not_found(
    service: ContactChangeServiceImpl, store: Any
) -> None:
    # 4.14: a member cannot cancel another member's request; NotFound (not
    # Forbidden) so that request ids are not revealed to other members.
    owner = _seed_member_and_account(store)
    other = _seed_member_and_account(store, email=Email("other@example.com"))
    request = make_contact_change_request(member=other)
    store.contact_changes[request.id] = request

    with pytest.raises(NotFound) as exc:
        service.cancel(_member_actor(owner), request.id)
    assert exc.value.code == "CONTACT_CHANGE_NOT_FOUND"
    assert store.contact_changes[request.id].status is ContactChangeStatus.PENDING


def test_cancel_unknown_request_raises_not_found(
    service: ContactChangeServiceImpl, store: Any
) -> None:
    member = _seed_member_and_account(store)

    with pytest.raises(NotFound) as exc:
        service.cancel(_member_actor(member), uuid4())
    assert exc.value.code == "NOT_FOUND"


@pytest.mark.parametrize(
    "status",
    [
        ContactChangeStatus.APPROVED,
        ContactChangeStatus.REJECTED,
        ContactChangeStatus.CANCELLED,
    ],
    ids=["approved", "rejected", "already_cancelled"],
)
def test_cancel_non_pending_raises_not_pending(
    service: ContactChangeServiceImpl, store: Any, status: ContactChangeStatus
) -> None:
    member = _seed_member_and_account(store)
    request = make_contact_change_request(member=member)
    request.status = status
    store.contact_changes[request.id] = request

    with pytest.raises(RuleViolation) as exc:
        service.cancel(_member_actor(member), request.id)
    assert exc.value.code == "CONTACT_CHANGE_NOT_PENDING"
    assert store.contact_changes[request.id].status is status


# --------------------------------------------------------------------------- #
# approve
# --------------------------------------------------------------------------- #


def test_approve_email_change_syncs_account_and_revokes_sessions(
    service: ContactChangeServiceImpl, store: Any, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.14: approve applies the proposed fields, keeps the login account in
    # sync, revokes the member's sessions, and records the decision event.
    member = _seed_member_and_account(store)
    session = _seed_session(store, member.user_id)
    other_session = _seed_session(store, uuid4())
    actor = _member_actor(member)
    captured = _capture_events(fake_world)
    request_id = service.submit(actor, ContactChangeCommand(email="new@example.com"))

    service.approve(librarian, request_id, None)

    request = store.contact_changes[request_id]
    assert request.status is ContactChangeStatus.APPROVED
    assert request.decided_by == librarian.user_id
    assert request.decided_at == NOW
    assert request.decision_reason is None  # the v1 domain stores no reason on an approval
    assert store.members[member.id].email == Email("new@example.com")  # applied and lower-cased
    assert store.members[member.id].version == 2
    assert store.accounts[member.user_id].email == Email("new@example.com")  # account in sync
    assert session.revoked_at == NOW  # the member's sessions revoked
    assert other_session.revoked_at is None  # other users untouched
    assert captured == [
        ContactChangeDecided(
            occurred_at=NOW, request_id=request_id, member_id=member.id, approved=True
        )
    ]


def test_approve_without_email_change_leaves_account_and_sessions_alone(
    service: ContactChangeServiceImpl, store: Any, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    member = _seed_member_and_account(store)
    session = _seed_session(store, member.user_id)
    actor = _member_actor(member)
    captured = _capture_events(fake_world)
    request_id = service.submit(
        actor, ContactChangeCommand(phone="+44999888777", address="2 Engine Street")
    )

    service.approve(librarian, request_id, None)

    updated = store.members[member.id]
    assert updated.phone.value == "+44999888777"
    assert updated.address == "2 Engine Street"
    assert updated.email == Email("ada@example.com")  # untouched
    assert updated.version == 2
    assert store.accounts[member.user_id].email == Email("ada@example.com")  # account untouched
    assert session.revoked_at is None  # no email change: nothing revoked
    assert captured == [
        ContactChangeDecided(
            occurred_at=NOW, request_id=request_id, member_id=member.id, approved=True
        )
    ]


def test_approve_by_member_actor_is_forbidden(
    service: ContactChangeServiceImpl, store: Any
) -> None:
    # 4.14: a member actor cannot approve or reject (four-eyes: the member
    # proposed it, a librarian must decide).
    member = _seed_member_and_account(store)
    actor = _member_actor(member)
    request_id = service.submit(actor, ContactChangeCommand(address="2 Engine Street"))

    with pytest.raises(Forbidden) as exc:
        service.approve(actor, request_id, None)
    assert exc.value.code == "FORBIDDEN"
    assert store.contact_changes[request_id].status is ContactChangeStatus.PENDING
    assert store.members[member.id].version == 1  # nothing staged


@pytest.mark.parametrize(
    "status",
    [
        ContactChangeStatus.APPROVED,
        ContactChangeStatus.REJECTED,
        ContactChangeStatus.CANCELLED,
    ],
    ids=["approved", "rejected", "cancelled"],
)
def test_approve_non_pending_raises_not_pending(
    service: ContactChangeServiceImpl,
    store: Any,
    librarian: Actor,
    status: ContactChangeStatus,
    fake_world: dict[str, Any],
) -> None:
    member = _seed_member_and_account(store)
    request = make_contact_change_request(member=member)
    request.status = status
    store.contact_changes[request.id] = request
    captured = _capture_events(fake_world)

    with pytest.raises(RuleViolation) as exc:
        service.approve(librarian, request.id, None)
    assert exc.value.code == "CONTACT_CHANGE_NOT_PENDING"
    assert store.contact_changes[request.id].status is status
    assert store.members[member.id].version == 1  # the member is untouched
    assert captured == []  # nothing published


def test_approve_unknown_request_raises_not_found(
    service: ContactChangeServiceImpl, store: Any, librarian: Actor
) -> None:
    with pytest.raises(NotFound) as exc:
        service.approve(librarian, uuid4(), None)
    assert exc.value.code == "NOT_FOUND"


def test_approve_email_taken_meanwhile_refuses_and_keeps_request_pending(
    service: ContactChangeServiceImpl, store: Any, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.14: email uniqueness is re-checked at approval time; if the address
    # was taken meanwhile the approval is refused and the request stays pending.
    member = _seed_member_and_account(store)
    session = _seed_session(store, member.user_id)
    actor = _member_actor(member)
    captured = _capture_events(fake_world)
    request_id = service.submit(actor, ContactChangeCommand(email="taken@example.com"))
    _seed_member_and_account(store, email=Email("taken@example.com"))  # taken meanwhile

    with pytest.raises(Conflict) as exc:
        service.approve(librarian, request_id, None)
    assert exc.value.code == "EMAIL_EXISTS"

    request = store.contact_changes[request_id]
    assert request.status is ContactChangeStatus.PENDING  # the request stays pending
    assert request.decided_by is None and request.decided_at is None
    assert store.members[member.id].email == Email("ada@example.com")  # the member is untouched
    assert store.accounts[member.user_id].email == Email("ada@example.com")
    assert session.revoked_at is None  # nothing committed: nothing revoked
    assert captured == []  # nothing published


def test_approve_when_librarian_already_applied_the_email_change(
    service: ContactChangeServiceImpl, store: Any, librarian: Actor
) -> None:
    # While a request is pending a librarian may edit the member (R12). If that
    # edit already set the email to the proposed value, the approval is a no-op
    # for the email: no re-check, no re-sync, no session revocation.
    member = _seed_member_and_account(store)
    session = _seed_session(store, member.user_id)
    actor = _member_actor(member)
    request_id = service.submit(actor, ContactChangeCommand(email="new@example.com"))

    # A librarian edit committed while the request was pending (as update_contact does):
    store.members[member.id].email = Email("new@example.com")
    store.accounts[member.user_id].email = Email("new@example.com")
    store.members[member.id].version = 2

    service.approve(librarian, request_id, None)

    assert store.contact_changes[request_id].status is ContactChangeStatus.APPROVED
    assert store.members[member.id].email == Email("new@example.com")
    assert store.members[member.id].version == 3
    assert store.accounts[member.user_id].email == Email("new@example.com")
    assert session.revoked_at is None  # the email did not change at approval


# --------------------------------------------------------------------------- #
# reject
# --------------------------------------------------------------------------- #


def test_reject_records_reason_and_touches_nothing_on_the_member(
    service: ContactChangeServiceImpl, store: Any, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.14: reject with a reason records the event (not approved) and changes
    # nothing on the member.
    member = _seed_member_and_account(store)
    session = _seed_session(store, member.user_id)
    actor = _member_actor(member)
    captured = _capture_events(fake_world)
    request_id = service.submit(
        actor, ContactChangeCommand(email="new@example.com", address="2 Engine Street")
    )

    service.reject(librarian, request_id, "  outdated address  ")

    request = store.contact_changes[request_id]
    assert request.status is ContactChangeStatus.REJECTED
    assert request.decided_by == librarian.user_id
    assert request.decided_at == NOW
    assert request.decision_reason == "outdated address"  # stored stripped
    assert store.members[member.id].email == Email("ada@example.com")  # the member is untouched
    assert store.members[member.id].address == "1 Analytical Way"
    assert store.members[member.id].version == 1
    assert store.accounts[member.user_id].email == Email("ada@example.com")
    assert session.revoked_at is None
    assert captured == [
        ContactChangeDecided(
            occurred_at=NOW, request_id=request_id, member_id=member.id, approved=False
        )
    ]


def test_reject_by_member_actor_is_forbidden(
    service: ContactChangeServiceImpl, store: Any
) -> None:
    member = _seed_member_and_account(store)
    actor = _member_actor(member)
    request_id = service.submit(actor, ContactChangeCommand(address="2 Engine Street"))

    with pytest.raises(Forbidden) as exc:
        service.reject(actor, request_id, "why not")
    assert exc.value.code == "FORBIDDEN"
    assert store.contact_changes[request_id].status is ContactChangeStatus.PENDING


@pytest.mark.parametrize("reason", ["", "   ", "\t"], ids=["empty", "spaces", "tab"])
def test_reject_without_reason_is_refused_and_publishes_nothing(
    service: ContactChangeServiceImpl,
    store: Any,
    librarian: Actor,
    reason: str,
    fake_world: dict[str, Any],
) -> None:
    # 4.14: reject without a reason is refused; the request stays pending.
    member = _seed_member_and_account(store)
    actor = _member_actor(member)
    captured = _capture_events(fake_world)
    request_id = service.submit(actor, ContactChangeCommand(address="2 Engine Street"))

    with pytest.raises(RuleViolation) as exc:
        service.reject(librarian, request_id, reason)
    assert exc.value.code == "REJECTION_REASON_REQUIRED"
    assert store.contact_changes[request_id].status is ContactChangeStatus.PENDING
    assert captured == []  # nothing published


@pytest.mark.parametrize(
    "status",
    [
        ContactChangeStatus.APPROVED,
        ContactChangeStatus.REJECTED,
        ContactChangeStatus.CANCELLED,
    ],
    ids=["approved", "rejected", "cancelled"],
)
def test_reject_non_pending_raises_not_pending(
    service: ContactChangeServiceImpl,
    store: Any,
    librarian: Actor,
    status: ContactChangeStatus,
    fake_world: dict[str, Any],
) -> None:
    member = _seed_member_and_account(store)
    request = make_contact_change_request(member=member)
    request.status = status
    store.contact_changes[request.id] = request
    captured = _capture_events(fake_world)

    with pytest.raises(RuleViolation) as exc:
        service.reject(librarian, request.id, "reason")
    assert exc.value.code == "CONTACT_CHANGE_NOT_PENDING"
    assert store.contact_changes[request.id].status is status
    assert store.members[member.id].version == 1  # the member is untouched
    assert captured == []  # nothing published


def test_reject_unknown_request_raises_not_found(
    service: ContactChangeServiceImpl, store: Any, librarian: Actor
) -> None:
    with pytest.raises(NotFound) as exc:
        service.reject(librarian, uuid4(), "no")
    assert exc.value.code == "NOT_FOUND"
