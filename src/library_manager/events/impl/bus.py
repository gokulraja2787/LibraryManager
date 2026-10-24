"""The in-process, synchronous event bus (the only v1 implementation)."""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Sequence

from library_manager.events.base import DomainEvent, Handler

logger = logging.getLogger(__name__)


class InProcessEventBus:
    def __init__(self) -> None:
        self._handlers: dict[type[DomainEvent], list[Handler]] = defaultdict(list)

    def subscribe(self, event_type: type[DomainEvent], handler: Handler) -> None:
        self._handlers[event_type].append(handler)

    def publish(self, events: Sequence[DomainEvent]) -> None:
        for event in events:
            for event_type in event.__class__.__mro__:
                for handler in self._handlers.get(event_type, []):
                    try:
                        handler(event)
                    except Exception as exc:
                        logger.error(
                            "Event handler %s failed for %s: %s",
                            getattr(handler, "__qualname__", repr(handler)),
                            type(event).__name__,
                            exc,
                            exc_info=True,
                        )
