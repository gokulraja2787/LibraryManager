"""Shared application DTOs: the authenticated actor and paging helpers (04-interfaces section 2)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from library_manager.domains.common import Role


@dataclass(frozen=True)
class Actor:
    """Who is calling: the identity for authorisation and the audit trail."""

    user_id: UUID
    role: Role
    member_id: UUID | None  # set only for members
    session_id: UUID


@dataclass(frozen=True)
class PageRequest:
    limit: int = 20  # 1..100
    offset: int = 0


@dataclass(frozen=True)
class Page[T]:
    items: Sequence[T]
    total: int
    limit: int
    offset: int


# --- embedded references (read-only) ----------------------------------------
# Plain dataclass mirrors of the pydantic refs in dto/api/common.py, for the
# application (non-pydantic) views.


@dataclass(frozen=True)
class BookRef:
    id: UUID
    isbn: str
    title: str
    author: str


@dataclass(frozen=True)
class CopyRef:
    id: UUID
    barcode: str


@dataclass(frozen=True)
class MemberRef:
    id: UUID
    membership_no: str
    full_name: str


@dataclass(frozen=True)
class UserRef:
    id: UUID
    email: str
    role: Role
