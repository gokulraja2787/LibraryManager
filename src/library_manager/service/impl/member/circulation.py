"""Circulation service implementation (04-interfaces section 7/8, plan 4.15).

Issue, return and renew (R1-R7, R10). ``issue`` and ``return_copy`` are
librarian only (R10); ``renew`` is allowed for the loan's own member as well
as librarians (R11) - another member's loan reads as ``NotFound`` so loan ids
are not revealed. Authorisation runs before the UoW opens where a role check
applies; each method opens one UoW, calls the domain behaviour, and commits.
On any failure the UoW rolls back, so a refused write leaves the store
untouched and publishes no events.

Lock order is **member -> copy -> loan -> reservation** whenever the ids are
known up front (issue: member, then copy; renew: member, copy, then the loan
it looked up). ``return_copy`` starts from a barcode, so the copy is locked
first and the member only once the copy's loan reveals it: its deterministic
order is copy -> loan -> member -> reservation. A fixed order per use case
is what keeps concurrent issue/return/renew from deadlocking.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from uuid import UUID

from library_manager.domains.authz import require_librarian
from library_manager.domains.common import Barcode, Conflict, NotFound, Role, RuleViolation
from library_manager.domains.inventory import Book, BookCopy, CopyStatus
from library_manager.domains.member import Loan, LoanStatus, Member
from library_manager.domains.policy import LoanPolicy
from library_manager.dto.app.member import (
    LoanView,
    RenewBlockedReason,
    ReservationReadyView,
    ReturnOutcome,
)
from library_manager.dto.common import Actor, BookRef, CopyRef, MemberRef
from library_manager.events.member import (
    LoanIssued,
    LoanRenewed,
    LoanReturned,
    ReservationReady,
)
from library_manager.repositories.uow import CirculationUoW
from library_manager.service.common import Clock, IdGenerator
from library_manager.service.member import CirculationService


class CirculationServiceImpl(CirculationService):
    """Circulation write side: issue (R2-R4), return (R6), renew (R7).

    ``issue`` checks the member before the copy, in a fixed order (status,
    active-loan limit, overdue loans, R2/R3; then copy availability, R4). A
    copy on the hold shelf can only be issued to the member whose READY
    reservation holds it, and that reservation is fulfilled by the issue.
    ``return_copy`` gives the copy to the oldest waiting reservation when
    one exists (R6); the outcome carries the reserving member's details for
    the notification. ``renew`` appends one ``LoanVersion`` per renewal
    (R7) and is guarded against double-clicks by ``expected_version``.
    """

    def __init__(
        self,
        uow_factory: Callable[[], CirculationUoW],
        policy: LoanPolicy,
        clock: Clock,
        ids: IdGenerator,
    ) -> None:
        self._uow_factory = uow_factory
        self._policy = policy
        self._clock = clock
        self._ids = ids

    # ------------------------------------------------------------------ #
    # issue
    # ------------------------------------------------------------------ #

    def issue(self, actor: Actor, member_id: UUID, barcode: str) -> UUID:
        """Issue a copy to a member (R2-R4, R10); returns the new loan's id.

        The member checks run before the copy checks: the member must be
        active, below the active-loan limit, and free of overdue loans
        (R2, R3). The copy must be issuable: ``AVAILABLE``, or
        ``ON_HOLD_SHELF`` held by a READY reservation for exactly this
        member, which the issue then fulfils (R4). The due date is
        today + the loan period (R1).
        """
        require_librarian(actor)
        with self._uow_factory() as uow:
            # lock order: member first (its checks run first, too)
            member = uow.members.get_for_update(member_id)
            member.ensure_can_borrow()
            if uow.loans.count_active(member.id) >= self._policy.max_active_loans:
                raise RuleViolation(
                    "LOAN_LIMIT_REACHED",
                    f"The member already has the maximum of "
                    f"{self._policy.max_active_loans} active loans.",
                )
            if uow.loans.has_overdue(member.id, self._clock.today()):
                raise RuleViolation(
                    "MEMBER_HAS_OVERDUE",
                    "The member has an overdue loan and cannot borrow.",
                )

            # then the copy (Barcode validation is part of the copy step)
            copy = uow.copies.get_by_barcode_for_update(Barcode(barcode))
            if copy.status is CopyStatus.ON_LOAN:
                raise RuleViolation("COPY_NOT_AVAILABLE", "Copy is currently on loan.")
            if copy.status in (CopyStatus.WITHDRAWN, CopyStatus.LOST):
                raise RuleViolation("COPY_NOT_AVAILABLE", "Copy is not available.")
            if copy.status is CopyStatus.ON_HOLD_SHELF:
                held_for = uow.reservations.find_ready_for(member.id, copy.id)
                if held_for is None:
                    raise RuleViolation(
                        "COPY_RESERVED_FOR_OTHER", "Copy is reserved for another member."
                    )
                reservation = uow.reservations.get_for_update(held_for.id)
                reservation.fulfil()

            copy.mark_on_loan()
            loan = Loan.issue(
                id=self._ids.new_id(),
                member_id=member.id,
                copy_id=copy.id,
                book_id=copy.book_id,
                issued_at=self._clock.now(),
                today=self._clock.today(),
                performed_by=actor.user_id,
                policy=self._policy,
                version_id=self._ids.new_id(),
            )
            uow.loans.add(loan)
            uow.record(
                LoanIssued(
                    occurred_at=self._clock.now(),
                    loan_id=loan.id,
                    member_id=member.id,
                    book_id=copy.book_id,
                )
            )
            uow.commit()
        return loan.id

    # ------------------------------------------------------------------ #
    # return
    # ------------------------------------------------------------------ #

    def return_copy(self, actor: Actor, barcode: str) -> ReturnOutcome:
        """Return a copy (R6, R10).

        The copy goes back as ``AVAILABLE``, or to the hold shelf when a
        reservation waits: the oldest ``WAITING`` reservation becomes
        ``READY`` with a pickup deadline of now + the hold window (R6, R7a),
        and the outcome carries the reserving member's details for the
        notification. The event is recorded with ``returned_late`` when the
        copy came back after its due date.
        """
        require_librarian(actor)
        bc = Barcode(barcode)  # RuleViolation(VALIDATION_ERROR) for bad input
        with self._uow_factory() as uow:
            # lock order: copy (by barcode) -> loan -> member -> reservation
            copy = uow.copies.get_by_barcode_for_update(bc)
            if copy.status is not CopyStatus.ON_LOAN:
                raise RuleViolation("LOAN_NOT_ACTIVE", "Copy is not currently on loan.")
            loan = uow.loans.get_active_for_copy_for_update(copy.id)
            if loan is None:
                raise RuleViolation("LOAN_NOT_ACTIVE", "The copy has no active loan.")
            member = uow.members.get_for_update(loan.member_id)
            book = uow.books.get(copy.book_id)

            today = self._clock.today()
            now = self._clock.now()
            loan.close(returned_at=now)
            uow.record(
                LoanReturned(
                    occurred_at=now,
                    loan_id=loan.id,
                    member_id=loan.member_id,
                    returned_late=today > loan.due_date,
                )
            )

            next_waiting = uow.reservations.next_waiting_for_update(copy.book_id)
            if next_waiting is not None:
                # R6: the oldest waiter gets the copy, held on the shelf
                copy.mark_returned(hold=True)
                next_waiting.mark_ready(copy.id, now, self._policy)
                deadline = self._policy.pickup_deadline_from(now)
                uow.record(
                    ReservationReady(
                        occurred_at=now,
                        reservation_id=next_waiting.id,
                        member_id=next_waiting.member_id,
                        pickup_deadline=deadline,
                    )
                )
                reserving_member = uow.members.get(next_waiting.member_id)
                outcome = ReturnOutcome(
                    loan=self._loan_view(loan, member, book, copy, today),
                    copy_status=CopyStatus.ON_HOLD_SHELF,
                    reservation_ready=ReservationReadyView(
                        reservation_id=next_waiting.id,
                        member=MemberRef(
                            reserving_member.id,
                            reserving_member.membership_no,
                            reserving_member.full_name,
                        ),
                        pickup_deadline=deadline,
                    ),
                )
            else:
                copy.mark_returned(hold=False)
                outcome = ReturnOutcome(
                    loan=self._loan_view(loan, member, book, copy, today),
                    copy_status=CopyStatus.AVAILABLE,
                )
            uow.commit()
        return outcome

    # ------------------------------------------------------------------ #
    # renew
    # ------------------------------------------------------------------ #

    def renew(self, actor: Actor, loan_id: UUID, expected_version: int) -> None:
        """Renew the loan's due date (R7, R11); the member's own or librarian.

        The loan is looked up without a lock first so its owner is known for
        the ownership check; a member renewing another member's loan gets
        ``NotFound`` (loan ids are not revealed). The rows are then locked in
        the canonical order (member -> copy -> loan). ``expected_version``
        guards against double-clicks: a second identical call sees the
        bumped version and gets ``VERSION_CONFLICT`` instead of a second
        renewal. Loan-level blockers are reported before member-level ones
        (plan section 7, decision 4): not active, overdue, renewal limit,
        waiting reservation; then the member's status and other overdue
        loans (R3).
        """
        with self._uow_factory() as uow:
            loan = uow.loans.get(loan_id)
            if actor.role is not Role.LIBRARIAN:
                if actor.role is not Role.MEMBER or actor.member_id != loan.member_id:
                    raise NotFound("LOAN_NOT_FOUND", "Loan not found.")

            # lock order: member -> copy -> loan (the looked-up loan, re-locked)
            member = uow.members.get_for_update(loan.member_id)
            uow.copies.get_for_update(loan.copy_id)
            loan = uow.loans.get_for_update(loan.id)

            if loan.current_version != expected_version:
                raise Conflict(
                    "VERSION_CONFLICT",
                    f"Stale update: expected version {expected_version}, "
                    f"the loan is at version {loan.current_version}.",
                )

            # loan-level blockers, in deterministic order
            if loan.returned_at is not None:
                raise RuleViolation("LOAN_NOT_ACTIVE", "The loan has already been returned.")
            today = self._clock.today()
            if today > loan.due_date:
                raise RuleViolation("LOAN_OVERDUE", "An overdue loan cannot be renewed.")
            if loan.current_version - 1 >= self._policy.max_renewals:
                raise RuleViolation(
                    "RENEWAL_LIMIT_REACHED", "The loan has reached its renewal limit."
                )
            has_waiting = uow.reservations.has_waiting(loan.book_id)
            if has_waiting:
                raise RuleViolation(
                    "BOOK_HAS_WAITING_RESERVATIONS", "Another member is waiting for this book."
                )

            # member-level blockers (R3)
            member.ensure_can_borrow()
            if uow.loans.has_other_overdue(member.id, exclude_loan_id=loan.id, today=today):
                raise RuleViolation(
                    "MEMBER_HAS_OVERDUE",
                    "The member has an overdue loan and cannot renew.",
                )

            version = loan.renew(
                today=today,
                performed_by=actor.user_id,
                created_at=self._clock.now(),
                policy=self._policy,
                has_waiting=has_waiting,
                version_id=self._ids.new_id(),
            )
            uow.record(
                LoanRenewed(
                    occurred_at=self._clock.now(),
                    loan_id=loan.id,
                    version_no=version.version_no,
                    due_date=version.due_date,
                )
            )
            uow.commit()

    # ------------------------------------------------------------------ #
    # helpers
    # ------------------------------------------------------------------ #

    def _loan_view(
        self, loan: Loan, member: Member, book: Book, copy: BookCopy, today: date
    ) -> LoanView:
        """The loan as the outcome's read model.

        ``renew_blocker`` is the same call the query services use, so the
        view cannot disagree with the service: a returned loan reads
        ``LOAN_NOT_ACTIVE`` and is not renewable.
        """
        renewals_used = loan.current_version - 1
        is_overdue = loan.returned_at is None and today > loan.due_date
        reason = loan.renew_blocker(today, self._policy, has_waiting=False)
        return LoanView(
            id=loan.id,
            member=MemberRef(member.id, member.membership_no, member.full_name),
            book=BookRef(book.id, book.isbn.value, book.title, book.author),
            copy=CopyRef(copy.id, copy.barcode.value),
            status=LoanStatus.RETURNED if loan.returned_at is not None else LoanStatus.ACTIVE,
            issued_at=loan.issued_at,
            due_date=loan.due_date,
            returned_at=loan.returned_at,
            current_version=loan.current_version,
            renewals_used=renewals_used,
            renewals_remaining=max(0, self._policy.max_renewals - renewals_used),
            is_overdue=is_overdue,
            days_overdue=(today - loan.due_date).days if is_overdue else 0,
            can_renew=reason is None,
            renew_blocked_reason=RenewBlockedReason(reason) if reason is not None else None,
        )
