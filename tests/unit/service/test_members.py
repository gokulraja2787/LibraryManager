"""Unit tests for MemberServiceImpl (05-implementation-plan section 4.13) - R10, R12."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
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
    ContactChangeRequest,
    ContactChanges,
    ContactChangeStatus,
    Loan,
    Member,
    MemberStatus,
)
from library_manager.dto.app.member import (
    ContactUpdateCommand,
    EnrolCommand,
    MemberStatusCommand,
)
from library_manager.dto.common import Actor
from library_manager.service.impl.member.members import MemberServiceImpl
from tests.builders import (
    TODAY,
    make_auth_session,
    make_contact_change_request,
    make_loan,
    make_member,
    make_user_account,
)
from tests.fakes.in_memory import FixedClock, PlainHasher, SequentialIds, make_fake_world

NOW = datetime(2026, 10, 24, 10, 0, tzinfo=UTC)

PASSWORD = "initial-password-123"


@pytest.fixture
def fake_world() -> dict[str, Any]:
    return make_fake_world(now=NOW)


@pytest.fixture
def uow_factory(fake_world: dict[str, Any]) -> Any:
    return fake_world["uow"]


@pytest.fixture
def clock(fake_world: dict[str, Any]) -> FixedClock:
    return fake_world["clock"]


@pytest.fixture
def ids(fake_world: dict[str, Any]) -> SequentialIds:
    return fake_world["ids"]


@pytest.fixture
def hasher(fake_world: dict[str, Any]) -> PlainHasher:
    return fake_world["hasher"]


@pytest.fixture
def members(
    uow_factory: Any, hasher: PlainHasher, clock: FixedClock, ids: SequentialIds
) -> MemberServiceImpl:
    return MemberServiceImpl(uow_factory=uow_factory, hasher=hasher, clock=clock, ids=ids)


@pytest.fixture
def librarian() -> Actor:
    return Actor(user_id=uuid4(), role=Role.LIBRARIAN, member_id=None, session_id=uuid4())


@pytest.fixture
def member() -> Actor:
    return Actor(user_id=uuid4(), role=Role.MEMBER, member_id=uuid4(), session_id=uuid4())


def _store(fake_world: dict[str, Any]) -> Any:
    return fake_world["store"]


def _seed_member_and_account(store: Any, **kw: Any) -> Member:
    """A committed member with its login account (the normal pair after enrol).

    Returns the member; the account is asserted through the store, since the
    UoW commits its working copies back into the store.
    """
    m = make_member(**kw)
    store.members[m.id] = m
    store.accounts[m.user_id] = make_user_account(id=m.user_id, email=m.email)
    return m


def _seed_session(store: Any, user_id: UUID, **kw: Any) -> AuthSession:
    session = make_auth_session(user_id=user_id, **kw)
    store.sessions[session.id] = session
    return session


def _seed_loan(store: Any, member_id: UUID, **kw: Any) -> Loan:
    loan = make_loan(member_id=member_id, **kw)
    store.loans[loan.id] = loan
    return loan


# --------------------------------------------------------------------------- #
# R10: librarian only
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("method", ["enrol", "update_contact", "change_status"])
def test_member_actor_is_refused_on_every_member_method(
    method: str,
    members: MemberServiceImpl,
    member: Actor,
    fake_world: dict[str, Any],
) -> None:
    # 4.13: a member actor gets Forbidden on all three write methods (R10),
    # and nothing is staged.
    store = _store(fake_world)
    with pytest.raises(Forbidden) as exc:
        if method == "enrol":
            members.enrol(
                member,
                EnrolCommand(full_name="X", email="x@example.com", initial_password=PASSWORD),
            )
        elif method == "update_contact":
            members.update_contact(
                member, uuid4(), ContactUpdateCommand(version=1, phone="+441234567890")
            )
        else:
            members.change_status(
                member, uuid4(), MemberStatusCommand(version=1, status=MemberStatus.CLOSED)
            )
    assert exc.value.code == "FORBIDDEN"
    assert store.members == {} and store.accounts == {}  # nothing was staged


# --------------------------------------------------------------------------- #
# enrol
# --------------------------------------------------------------------------- #


def test_enrol_creates_member_and_account_in_one_transaction(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.13: enrol creates member and user account in one transaction, with
    # ACTIVE status, a generated membership number, and a hashed password.
    store = _store(fake_world)
    member_id = members.enrol(
        librarian,
        EnrolCommand(
            full_name="Ada Lovelace",
            email="Ada@Example.COM",
            phone="+441234567890",
            address="1 Analytical Way",
            initial_password=PASSWORD,
        ),
    )

    assert len(store.members) == 1 and len(store.accounts) == 1
    member = store.members[member_id]
    assert member.status is MemberStatus.ACTIVE
    assert member.membership_no == "M-000001"  # generated, never accepted in the request
    assert member.full_name == "Ada Lovelace"
    assert member.email == Email("ada@example.com")  # stored lower-case
    assert member.enrolled_on == TODAY
    assert member.phone.value == "+441234567890"
    assert member.address == "1 Analytical Way"

    account = store.accounts[member.user_id]
    assert account.role is Role.MEMBER
    assert account.email == member.email
    assert account.is_active is True


def test_enrol_without_optional_fields_leaves_them_empty(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    member_id = members.enrol(
        librarian, EnrolCommand(full_name="A", email="a@example.com", initial_password=PASSWORD)
    )
    member = store.members[member_id]
    assert member.phone is None
    assert member.address is None


def test_enrol_hashes_password_and_never_stores_plain(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any], hasher: PlainHasher
) -> None:
    # 4.13: the password is hashed, never stored plain.
    store = _store(fake_world)
    members.enrol(
        librarian, EnrolCommand(full_name="A", email="a@example.com", initial_password=PASSWORD)
    )
    account = next(iter(store.accounts.values()))
    assert account.password_hash != PASSWORD
    assert hasher.verify(PASSWORD, account.password_hash) is True


def test_enrol_duplicate_email_raises_and_creates_nothing(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.13: duplicate email gives EMAIL_EXISTS, and nothing is created
    # (no orphan member, no orphan account).
    store = _store(fake_world)
    _seed_member_and_account(store, email=Email("ada@example.com"))

    with pytest.raises(Conflict) as exc:
        members.enrol(
            librarian,
            EnrolCommand(full_name="Other", email="ada@example.com", initial_password=PASSWORD),
        )
    assert exc.value.code == "EMAIL_EXISTS"
    assert len(store.members) == 1  # only the seeded member: no orphan member
    assert len(store.accounts) == 1  # only the seeded account: no orphan account


def test_enrol_email_uniqueness_is_case_insensitive(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    _seed_member_and_account(store, email=Email("ada@example.com"))
    with pytest.raises(Conflict) as exc:
        members.enrol(
            librarian,
            EnrolCommand(full_name="Other", email="ADA@EXAMPLE.COM", initial_password=PASSWORD),
        )
    assert exc.value.code == "EMAIL_EXISTS"
    assert len(store.members) == 1  # only the seeded member


@pytest.mark.parametrize(
    "overrides",
    [{"email": "not-an-email"}, {"phone": "012345"}],
    ids=["bad_email", "bad_phone"],
)
def test_enrol_rejects_invalid_input_and_creates_nothing(
    overrides: dict[str, Any],
    members: MemberServiceImpl,
    librarian: Actor,
    fake_world: dict[str, Any],
) -> None:
    store = _store(fake_world)
    fields: dict[str, Any] = {
        "full_name": "A",
        "email": "a@example.com",
        "initial_password": PASSWORD,
        **overrides,
    }
    with pytest.raises(RuleViolation) as exc:
        members.enrol(librarian, EnrolCommand(**fields))
    assert exc.value.code == "VALIDATION_ERROR"
    assert store.members == {} and store.accounts == {}


# --------------------------------------------------------------------------- #
# update_contact
# --------------------------------------------------------------------------- #


def test_update_contact_applies_immediately_and_bumps_version(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.13: update_contact by librarian applies immediately (R12).
    store = _store(fake_world)
    member = _seed_member_and_account(store)
    session = _seed_session(store, member.user_id)

    members.update_contact(
        librarian,
        member.id,
        ContactUpdateCommand(version=1, phone="+44999888777", address="2 Engine Street"),
    )

    updated = store.members[member.id]
    assert updated.phone.value == "+44999888777"
    assert updated.address == "2 Engine Street"
    assert updated.email == member.email  # not part of the update: untouched
    assert updated.version == 2
    assert store.accounts[member.user_id].email == member.email  # account stays in sync
    assert session.revoked_at is None  # no email change: nothing revoked


def test_update_contact_email_change_syncs_account_and_revokes_sessions(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.13: keeps user_account.email in sync; an email change revokes that
    # user's sessions (and only that user's).
    store = _store(fake_world)
    member = _seed_member_and_account(store, email=Email("ada@example.com"))
    session = _seed_session(store, member.user_id)
    other_session = _seed_session(store, uuid4())

    members.update_contact(
        librarian, member.id, ContactUpdateCommand(version=1, email="New-Ada@Example.COM")
    )

    updated = store.members[member.id]
    assert updated.email == Email("new-ada@example.com")  # lower-cased
    assert updated.version == 2
    assert store.accounts[member.user_id].email == Email("new-ada@example.com")  # in sync
    assert session.revoked_at == NOW  # the member's sessions revoked
    assert other_session.revoked_at is None  # other users untouched


def test_update_contact_same_email_is_a_noop(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # Sending the current email back changes nothing: no version bump and no
    # session revocation.
    store = _store(fake_world)
    member = _seed_member_and_account(store, email=Email("ada@example.com"))
    session = _seed_session(store, member.user_id)

    members.update_contact(
        librarian, member.id, ContactUpdateCommand(version=1, email="ada@example.com")
    )

    assert store.members[member.id].version == 1
    assert store.members[member.id].email == Email("ada@example.com")
    assert store.accounts[member.user_id].email == Email("ada@example.com")
    assert session.revoked_at is None


def test_update_contact_email_already_taken_gives_email_exists(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.13: email already taken gives EMAIL_EXISTS; nothing changes.
    store = _store(fake_world)
    member = _seed_member_and_account(store, email=Email("ada@example.com"))
    _seed_member_and_account(store, email=Email("other@example.com"))
    session = _seed_session(store, member.user_id)

    with pytest.raises(Conflict) as exc:
        members.update_contact(
            librarian, member.id, ContactUpdateCommand(version=1, email="other@example.com")
        )
    assert exc.value.code == "EMAIL_EXISTS"

    updated = store.members[member.id]
    assert updated.email == Email("ada@example.com")  # unchanged
    assert updated.version == 1
    assert store.accounts[member.user_id].email == Email("ada@example.com")
    assert session.revoked_at is None  # nothing committed: nothing revoked


def test_update_contact_pending_contact_change_request_stays_pending(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.13 / R12: a librarian edit does not touch the member's pending
    # contact change request; it stays pending with its original values.
    store = _store(fake_world)
    member = _seed_member_and_account(store)
    request: ContactChangeRequest = make_contact_change_request(
        member=member, changes=ContactChanges(address="3 Queue Lane")
    )
    store.contact_changes[request.id] = request

    members.update_contact(
        librarian, member.id, ContactUpdateCommand(version=1, phone="+44111222333")
    )

    stored = store.contact_changes[request.id]
    assert stored.status is ContactChangeStatus.PENDING
    assert stored.proposed == request.proposed
    assert stored.previous == request.previous
    assert stored.decided_by is None and stored.decided_at is None
    assert store.members[member.id].phone.value == "+44111222333"  # the edit still applied


def test_update_contact_stale_version_gives_version_conflict(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    member = _seed_member_and_account(store)
    with pytest.raises(Conflict) as exc:
        members.update_contact(
            librarian, member.id, ContactUpdateCommand(version=99, phone="+44111222333")
        )
    assert exc.value.code == "VERSION_CONFLICT"
    assert store.members[member.id].version == 1
    assert store.members[member.id].phone.value == "+441234567890"  # unchanged


@pytest.mark.parametrize(
    "overrides",
    [{"email": "not-an-email"}, {"phone": "012345"}],
    ids=["bad_email", "bad_phone"],
)
def test_update_contact_rejects_invalid_input_and_changes_nothing(
    overrides: dict[str, Any],
    members: MemberServiceImpl,
    librarian: Actor,
    fake_world: dict[str, Any],
) -> None:
    store = _store(fake_world)
    member = _seed_member_and_account(store)
    with pytest.raises(RuleViolation) as exc:
        members.update_contact(
            librarian, member.id, ContactUpdateCommand(version=1, **overrides)
        )
    assert exc.value.code == "VALIDATION_ERROR"
    assert store.members[member.id].version == 1
    assert store.members[member.id].phone.value == "+441234567890"  # unchanged


def test_update_contact_unknown_member_raises_not_found(
    members: MemberServiceImpl, librarian: Actor
) -> None:
    with pytest.raises(NotFound):
        members.update_contact(
            librarian, uuid4(), ContactUpdateCommand(version=1, address="X")
        )


# --------------------------------------------------------------------------- #
# change_status
# --------------------------------------------------------------------------- #


def test_change_status_to_closed_with_active_loans_refused(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.13: change_status to CLOSED with active loans gives
    # MEMBER_HAS_ACTIVE_LOANS; the status is unchanged.
    store = _store(fake_world)
    member = _seed_member_and_account(store)
    _seed_loan(store, member.id)  # an active loan

    with pytest.raises(RuleViolation) as exc:
        members.change_status(
            librarian, member.id, MemberStatusCommand(version=1, status=MemberStatus.CLOSED)
        )
    assert exc.value.code == "MEMBER_HAS_ACTIVE_LOANS"
    assert store.members[member.id].status is MemberStatus.ACTIVE
    assert store.members[member.id].version == 1
    assert store.accounts[member.user_id].is_active is True


def test_change_status_to_closed_without_active_loans_deactivates(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.13: closing is allowed with no active loans; CLOSED deactivates the
    # account and revokes the member's sessions.
    store = _store(fake_world)
    member = _seed_member_and_account(store)
    _seed_loan(store, member.id, returned_at=NOW + timedelta(days=1))  # returned: not active
    session = _seed_session(store, member.user_id)

    members.change_status(
        librarian,
        member.id,
        MemberStatusCommand(version=1, status=MemberStatus.CLOSED, reason="no longer a patron"),
    )

    assert store.members[member.id].status is MemberStatus.CLOSED
    assert store.members[member.id].version == 2
    assert store.accounts[member.user_id].is_active is False  # CLOSED deactivates the account
    assert session.revoked_at == NOW  # deactivating revokes the member's sessions


def test_change_status_suspended_revokes_sessions_but_keeps_account_active(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # 4.13: deactivating (suspending) revokes the member's sessions; only
    # CLOSED deactivates the login account.
    store = _store(fake_world)
    member = _seed_member_and_account(store)
    session = _seed_session(store, member.user_id)

    members.change_status(
        librarian,
        member.id,
        MemberStatusCommand(version=1, status=MemberStatus.SUSPENDED, reason="fines unpaid"),
    )

    assert store.members[member.id].status is MemberStatus.SUSPENDED
    assert store.members[member.id].version == 2
    assert store.accounts[member.user_id].is_active is True
    assert session.revoked_at == NOW


def test_change_status_back_to_active_reactivates_account(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    # CLOSED deactivated the account; moving the member back to ACTIVE
    # reactivates it so the member can log in again.
    store = _store(fake_world)
    member = _seed_member_and_account(store)
    members.change_status(
        librarian, member.id, MemberStatusCommand(version=1, status=MemberStatus.CLOSED)
    )
    assert store.accounts[member.user_id].is_active is False

    members.change_status(
        librarian, member.id, MemberStatusCommand(version=2, status=MemberStatus.ACTIVE)
    )

    assert store.members[member.id].status is MemberStatus.ACTIVE
    assert store.members[member.id].version == 3
    assert store.accounts[member.user_id].is_active is True


def test_change_status_to_same_status_is_a_noop(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    member = _seed_member_and_account(store)
    session = _seed_session(store, member.user_id)

    members.change_status(
        librarian, member.id, MemberStatusCommand(version=1, status=MemberStatus.ACTIVE)
    )

    assert store.members[member.id].version == 1
    assert store.accounts[member.user_id].is_active is True
    assert session.revoked_at is None  # no status change: nothing revoked


def test_change_status_stale_version_gives_version_conflict(
    members: MemberServiceImpl, librarian: Actor, fake_world: dict[str, Any]
) -> None:
    store = _store(fake_world)
    member = _seed_member_and_account(store)
    with pytest.raises(Conflict) as exc:
        members.change_status(
            librarian, member.id, MemberStatusCommand(version=99, status=MemberStatus.SUSPENDED)
        )
    assert exc.value.code == "VERSION_CONFLICT"
    assert store.members[member.id].status is MemberStatus.ACTIVE
    assert store.members[member.id].version == 1


def test_change_status_unknown_member_raises_not_found(
    members: MemberServiceImpl, librarian: Actor
) -> None:
    with pytest.raises(NotFound):
        members.change_status(
            librarian, uuid4(), MemberStatusCommand(version=1, status=MemberStatus.CLOSED)
        )
