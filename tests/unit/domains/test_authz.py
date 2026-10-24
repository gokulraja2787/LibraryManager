"""Unit tests for the authorisation rules in domains/authz.py (plan section 4.2)."""

from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest

from library_manager.domains.authz import require_librarian, require_self_or_librarian
from library_manager.domains.common import Forbidden, NotFound, Role


@dataclass(frozen=True)
class _Actor:
    """Minimal actor standing in for dto.common.Actor (not built until step 3)."""

    user_id: UUID
    role: Role
    member_id: UUID | None = None


LIBRARIAN = _Actor(user_id=uuid4(), role=Role.LIBRARIAN)
MEMBER_ID = uuid4()
MEMBER = _Actor(user_id=uuid4(), role=Role.MEMBER, member_id=MEMBER_ID)
OTHER_MEMBER_ID = uuid4()


def test_require_librarian_passes_for_librarian() -> None:
    require_librarian(LIBRARIAN)


def test_require_librarian_forbids_member() -> None:
    with pytest.raises(Forbidden) as excinfo:
        require_librarian(MEMBER)
    assert excinfo.value.code == "FORBIDDEN"


def test_require_self_or_librarian_passes_for_librarian_on_any_member() -> None:
    require_self_or_librarian(LIBRARIAN, OTHER_MEMBER_ID)


def test_require_self_or_librarian_passes_for_own_member_id() -> None:
    require_self_or_librarian(MEMBER, MEMBER_ID)


def test_require_self_or_librarian_hides_other_members_as_not_found() -> None:
    with pytest.raises(NotFound) as excinfo:
        require_self_or_librarian(MEMBER, OTHER_MEMBER_ID)
    assert excinfo.value.code == "NOT_FOUND"
