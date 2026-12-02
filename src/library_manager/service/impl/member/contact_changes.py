"""Contact-change workflow service (04-interfaces section 7/8, plan 4.14).

Four-eyes rule (R12): a member proposes a change to their own contact details,
and nothing is applied until a librarian approves it. The name can never
change through this workflow (R12a). Authorisation runs before the UoW opens;
each method opens one UoW, calls the domain behaviour, and commits. A decision
records a ``ContactChangeDecided`` event, which the UoW publishes after
commit; a refused decision publishes nothing and leaves the store untouched.
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from library_manager.domains.authz import require_librarian
from library_manager.domains.common import (
    Conflict,
    Email,
    Forbidden,
    NotFound,
    Phone,
    Role,
    RuleViolation,
)
from library_manager.domains.member import (
    UNSET,
    ContactChangeRequest,
    ContactChanges,
    Unset,
)
from library_manager.dto.app.member import ContactChangeCommand
from library_manager.dto.common import Actor
from library_manager.events.member import ContactChangeDecided
from library_manager.repositories.uow import MembersUoW
from library_manager.service.common import Clock, IdGenerator
from library_manager.service.member import ContactChangeService


def _provided(value: str | None) -> str | None:
    """A field counts as provided only when it is not ``None`` and not blank."""
    if value is None or value.strip() == "":
        return None
    return value


class ContactChangeServiceImpl(ContactChangeService):
    """Four-eyes contact changes (R12): members propose, librarians decide.

    ``submit`` and ``cancel`` are member-only and act on the member's own
    request; ``approve`` and ``reject`` are librarian-only. Approval applies
    the proposed fields to the member, keeps ``user_account.email`` in sync
    when the email changes, and revokes the member's sessions in that case.
    A decision records a ``ContactChangeDecided`` event, published by the UoW
    after commit.
    """

    def __init__(
        self,
        uow_factory: Callable[[], MembersUoW],
        clock: Clock,
        ids: IdGenerator,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._ids = ids

    # --- member side --------------------------------------------------------

    def submit(self, actor: Actor, cmd: ContactChangeCommand) -> UUID:
        """Record the member's proposed contact change; nothing is applied yet (R12).

        Fields left ``None`` (or blank) are ``UNSET`` and stay untouched.
        At most one request may be pending per member; a request that changes
        nothing is refused with ``NO_CHANGES`` by the entity.
        """
        if actor.role is not Role.MEMBER or actor.member_id is None:
            raise Forbidden("FORBIDDEN", "Only members can submit contact change requests.")
        member_id = actor.member_id

        email_raw = _provided(cmd.email)
        phone_raw = _provided(cmd.phone)
        address_raw = _provided(cmd.address)
        if email_raw is None and phone_raw is None and address_raw is None:
            raise RuleViolation(
                "EMPTY_CHANGE_REQUEST", "At least one contact field must be provided."
            )

        changes = ContactChanges(
            email=Email(email_raw) if email_raw is not None else UNSET,
            phone=Phone(phone_raw) if phone_raw is not None else UNSET,
            address=address_raw if address_raw is not None else UNSET,
        )

        with self._uow_factory() as uow:
            if uow.contact_changes.find_pending_for_member(member_id) is not None:
                raise Conflict(
                    "CONTACT_CHANGE_PENDING", "A contact change request is already pending."
                )
            member = uow.members.get_for_update(member_id)
            request = ContactChangeRequest.submit(
                id=self._ids.new_id(),
                member=member,
                changes=changes,
                now=self._clock.now(),
            )
            uow.contact_changes.add(request)
            uow.commit()
        return request.id

    def cancel(self, actor: Actor, request_id: UUID) -> None:
        """Cancel the member's own pending request; only a pending one can be cancelled (R12).

        A member cannot see or cancel another member's request: that is
        ``NotFound``, not ``Forbidden``, so request ids are not revealed.
        """
        if actor.role is not Role.MEMBER or actor.member_id is None:
            raise Forbidden("FORBIDDEN", "Only members can cancel a contact change request.")
        member_id = actor.member_id

        with self._uow_factory() as uow:
            request = uow.contact_changes.get_for_update(request_id)
            if request.member_id != member_id:
                raise NotFound("CONTACT_CHANGE_NOT_FOUND", "Contact change request not found.")
            request.cancel(self._clock.now())
            uow.commit()

    # --- librarian side -----------------------------------------------------

    def approve(self, actor: Actor, request_id: UUID, reason: str | None) -> None:
        """Apply the approved changes to the member (R12, four-eyes).

        When the email actually changes, the login account's email is updated
        in the same transaction and the member's sessions are revoked, because
        the old email can no longer log in. Email uniqueness is re-checked at
        approval time: if the address was taken meanwhile the approval is
        refused (``EMAIL_EXISTS``) and the request stays pending. The optional
        reason is accepted for API symmetry with ``reject``; the v1 domain
        model stores no reason on an approval.
        """
        require_librarian(actor)
        with self._uow_factory() as uow:
            request = uow.contact_changes.get_for_update(request_id)
            changes = request.approve(decided_by=actor.user_id, now=self._clock.now())
            member = uow.members.get_for_update(request.member_id)

            if not isinstance(changes.email, Unset) and changes.email != member.email:
                if uow.accounts.email_taken(changes.email, exclude_user_id=member.user_id):
                    raise Conflict(
                        "EMAIL_EXISTS", f"Email {changes.email.value} is already taken."
                    )
                account = uow.accounts.get(member.user_id)
                account.email = changes.email
                uow.sessions.revoke_all_for_user(member.user_id, self._clock.now())

            member.update_contact(changes)
            member.version += 1
            uow.record(
                ContactChangeDecided(
                    occurred_at=self._clock.now(),
                    request_id=request.id,
                    member_id=request.member_id,
                    approved=True,
                )
            )
            uow.commit()

    def reject(self, actor: Actor, request_id: UUID, reason: str) -> None:
        """Refuse the request with a mandatory reason; the member is untouched (R12)."""
        require_librarian(actor)
        if not reason or not reason.strip():
            raise RuleViolation(
                "REJECTION_REASON_REQUIRED",
                "A reason is required to reject a contact change request.",
            )

        with self._uow_factory() as uow:
            request = uow.contact_changes.get_for_update(request_id)
            request.reject(decided_by=actor.user_id, now=self._clock.now(), reason=reason.strip())
            uow.record(
                ContactChangeDecided(
                    occurred_at=self._clock.now(),
                    request_id=request.id,
                    member_id=request.member_id,
                    approved=False,
                )
            )
            uow.commit()
