"""Technical service interfaces: the clock and id generator (04-interfaces section 2)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Protocol
from uuid import UUID


class Clock(Protocol):
    def now(self) -> datetime: ...  # timezone-aware UTC

    def today(self) -> date: ...  # date in LIBRARY_TIMEZONE


class IdGenerator(Protocol):
    def new_id(self) -> UUID: ...
