"""Member write-side service implementation (04-interfaces section 7/8, plan 4.13).

Enrolment, librarian contact edits, and member status changes (R10, R12).
Authorisation runs before the UoW opens; each method opens one UoW, calls the
domain behaviour, and commits. On any failure the UoW rolls back, so a refused
write leaves the store untouched.
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from library_manager.domains.auth import UserAccount
from library_manager.domains.authz import require_librarian
from library_manager.domains.common import (
    Conflict,
    Email,
    Phone,
    Role,
)
from library_manager.domains.member import (
    UNSET,
    ContactChanges,
    Member,
    MemberStatus,
)
from library_manager.dto.app.member import (
    ContactUpdateCommand,
    EnrolCommand,
    MemberStatusCommand,
)
from library_manager.dto.common import Actor
from library_manager.repositories.uow import MembersUoW
from library_manager.service.common import Clock, IdGenerator
from library_manager.service.member import MemberService
from library_manager.service.security import PasswordHasher


class MemberServiceImpl(MemberService):
    """Member write side; all three methods are librarian only (R10).

    ``enrol`` creates the member and their login account in one transaction
    (the email is the login). ``update_contact`` applies a librarian's edit
    immediately (R12), keeps ``user_account.email`` in sync, and revokes the
    member's sessions when the login email changes. ``change_status`` refuses
    ``CLOSED`` while the member has active loans; leaving ``ACTIVE`` revokes
    the member's sessions, ``CLOSED`` additionally deactivates the login
    account, and moving back to ``ACTIVE`` reactivates it.
    """

    def __init__(
        self,
        uow_factory: Callable[[], MembersUoW],
        hasher: PasswordHasher,
        clock: Clock,
        ids: IdGenerator,
    ) -> None:
        self._uow_factory = uow_factory
        self._hasher = hasher
        self._clock = clock
        self._ids = ids

    def enrol(self, actor: Actor, cmd: EnrolCommand) -> UUID:
        """Create the member and their user account in one transaction (R10).

        The password is hashed on the spot and never stored plain. A duplicate
        email refuses the whole enrolment, so no orphan account or member row
        is left behind.
        """
        require_librarian(actor)
        email = Email(cmd.email)  # RuleViolation(VALIDATION_ERROR) for bad input
        phone = Phone(cmd.phone) if cmd.phone is not None else None

        with self._uow_factory() as uow:
            if uow.accounts.find_by_email(email) is not None:
                raise Conflict(
                    "EMAIL_EXISTS", f"A user account with email {email.value} already exists."
                )

            account = UserAccount(
                id=self._ids.new_id(),
                email=email,
                password_hash=self._hasher.hash(cmd.initial_password),
                role=Role.MEMBER,
            )
            uow.accounts.add(account)

            member = Member(
                id=self._ids.new_id(),
                user_id=account.id,
                membership_no=uow.members.next_membership_no(),
                full_name=cmd.full_name,
                email=email,
                status=MemberStatus.ACTIVE,
                enrolled_on=self._clock.today(),
                phone=phone,
                address=cmd.address,
            )
            uow.members.add(member)
            uow.commit()
        return member.id

    def update_contact(self, actor: Actor, member_id: UUID, cmd: ContactUpdateCommand) -> None:
        """Apply a librarian's contact edit immediately (R12).

        Only the fields present in the command are changed (a ``None`` field is
        not part of the update; the app-level command cannot express "clear").
        Changing the email updates the login email in the same transaction and
        revokes all of the member's sessions. The member's pending
        ``ContactChangeRequest`` is untouched and stays pending (R12).
        """
        require_librarian(actor)
        with self._uow_factory() as uow:
            member = uow.members.get(member_id)
            if cmd.version != member.version:
                raise Conflict(
                    "VERSION_CONFLICT",
                    f"Stale update: expected version {cmd.version}, "
                    f"the member is at version {member.version}.",
                )

            new_email = Email(cmd.email) if cmd.email is not None else None
            new_phone = Phone(cmd.phone) if cmd.phone is not None else None
            email_changed = new_email is not None and new_email != member.email

            if new_email is not None and uow.accounts.email_taken(
                new_email, exclude_user_id=member.user_id
            ):
                raise Conflict(
                    "EMAIL_EXISTS", f"A user account with email {new_email.value} already exists."
                )

            changed = (
                email_changed
                or (new_phone is not None and new_phone != member.phone)
                or (cmd.address is not None and cmd.address != member.address)
            )
            if not changed:
                uow.rollback()
                return

            member.update_contact(
                ContactChanges(
                    email=new_email if new_email is not None else UNSET,
                    phone=new_phone if new_phone is not None else UNSET,
                    address=cmd.address if cmd.address is not None else UNSET,
                )
            )
            member.version += 1

            if email_changed:
                account = uow.accounts.get(member.user_id)
                account.email = member.email
                uow.sessions.revoke_all_for_user(member.user_id, self._clock.now())
            uow.commit()

    def change_status(
        self, actor: Actor, member_id: UUID, cmd: MemberStatusCommand
    ) -> None:
        """Activate, suspend or close a member (R10, R12).

        ``CLOSED`` is refused while the member has active loans. Changing to
        ``SUSPENDED`` or ``CLOSED`` revokes all of the member's sessions;
        ``CLOSED`` additionally deactivates the login account, and moving back
        to ``ACTIVE`` reactivates it.
        """
        require_librarian(actor)
        with self._uow_factory() as uow:
            member = uow.members.get(member_id)
            if cmd.version != member.version:
                raise Conflict(
                    "VERSION_CONFLICT",
                    f"Stale update: expected version {cmd.version}, "
                    f"the member is at version {member.version}.",
                )

            previous = member.status
            member.change_status(cmd.status, uow.loans.count_active(member.id))
            if member.status is previous:
                uow.rollback()
                return

            member.version += 1
            account = uow.accounts.get(member.user_id)
            if member.status is MemberStatus.ACTIVE:
                account.activate()
            else:
                uow.sessions.revoke_all_for_user(member.user_id, self._clock.now())
                if member.status is MemberStatus.CLOSED:
                    account.deactivate()
            uow.commit()
