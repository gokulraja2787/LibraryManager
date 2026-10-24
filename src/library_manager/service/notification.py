"""Notification interfaces (04-interfaces section 6).

The notification flow is: claim the dedupe key (own short transaction) -> send ->
mark SENT, or on failure mark FAILED with the error, log at ERROR and record
``NotificationFailed``. A FAILED row is never retried by a job (R14); librarians
resend it manually.
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from library_manager.domains.auth import UserAccount
from library_manager.dto.app.member import ReservationReadyView
from library_manager.dto.app.system import (
    ContactChangeDecisionView,
    DuesReportView,
    EmailMessage,
    OverdueReminderView,
    SendResult,
)
from library_manager.dto.common import Actor


class Notifier(Protocol):
    def send(self, message: EmailMessage) -> None: ...  # raises on failure


class EmailComposer(Protocol):
    def overdue_reminder(self, view: OverdueReminderView) -> EmailMessage: ...

    def dues_report(self, report: DuesReportView, to: UserAccount) -> EmailMessage: ...

    def reservation_ready(self, view: ReservationReadyView) -> EmailMessage: ...

    def contact_change_decided(self, view: ContactChangeDecisionView) -> EmailMessage: ...


class NotificationService(Protocol):
    def send_once(self, message: EmailMessage, recipient_user_id: UUID | None) -> SendResult: ...

    def resend(
        self, actor: Actor, notification_id: UUID
    ) -> SendResult: ...  # librarian; FAILED only (R14)
