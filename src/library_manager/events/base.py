"""Domain event base types and the bus interface.

The bus is in-process and synchronous: handlers are called after commit, in the
order they subscribed. A handler that fails is logged and does not stop the
others or undo the committed use case (04-interfaces section 3).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class DomainEvent:
    """Base class for all domain events; carries only the timestamp."""

    occurred_at: datetime


Handler = Callable[[DomainEvent], None]


class EventBus(Protocol):
    def subscribe(self, event_type: type[DomainEvent], handler: Handler) -> None: ...

    def publish(self, events: Sequence[DomainEvent]) -> None: ...
