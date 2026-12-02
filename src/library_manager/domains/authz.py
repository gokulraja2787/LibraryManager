"""Pure authorisation rules over an actor.

``domains/`` must not import ``dto/``, so the actor shape is declared here
as a minimal protocol; ``dto.common.Actor`` satisfies it structurally.
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from library_manager.domains.common import Forbidden, NotFound, Role


class ActorLike(Protocol):
    """Structural view of the actor needed by authorisation rules (read-only)."""

    @property
    def user_id(self) -> UUID: ...

    @property
    def role(self) -> Role: ...

    @property
    def member_id(self) -> UUID | None: ...


def require_librarian(actor: ActorLike) -> None:
    """Raise Forbidden unless the actor is a librarian."""
    if actor.role is not Role.LIBRARIAN:
        raise Forbidden("FORBIDDEN", "This action requires a librarian.")


def require_self_or_librarian(actor: ActorLike, member_id: UUID) -> None:
    """Raise NotFound unless the actor is a librarian or the given member.

    A member asking about another member's resource gets NotFound (not
    Forbidden) so that member ids are not revealed.
    """
    if actor.role is Role.LIBRARIAN:
        return
    if actor.member_id is not None and actor.member_id == member_id:
        return
    raise NotFound("NOT_FOUND", "Resource not found.")
