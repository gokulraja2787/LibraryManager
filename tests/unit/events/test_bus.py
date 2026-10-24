"""Unit tests for the in-process event bus (plan section 4.9)."""

from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from library_manager.domains.common import DomainError
from library_manager.events.base import DomainEvent
from library_manager.events.impl.bus import InProcessEventBus

AT = datetime(2026, 10, 24, 10, 0, tzinfo=UTC)


@dataclass(frozen=True)
class Alpha(DomainEvent):
    pass


@dataclass(frozen=True)
class Beta(DomainEvent):
    pass


@dataclass(frozen=True)
class AlphaChild(Alpha):
    marker: int = 0


def _make(cls: type[DomainEvent]) -> DomainEvent:
    return cls(occurred_at=AT)


def test_handlers_are_called_for_their_event_type_only() -> None:
    bus = InProcessEventBus()
    seen: list[type[DomainEvent]] = []
    bus.subscribe(Alpha, lambda e: seen.append(type(e)))
    bus.subscribe(Beta, lambda e: seen.append(type(e)))

    bus.publish([_make(Alpha), _make(Beta), _make(Alpha)])

    assert seen == [Alpha, Beta, Alpha]


def test_handlers_run_in_subscription_order() -> None:
    bus = InProcessEventBus()
    calls: list[str] = []
    bus.subscribe(Alpha, lambda e: calls.append("first"))
    bus.subscribe(Alpha, lambda e: calls.append("second"))

    bus.publish([_make(Alpha)])

    assert calls == ["first", "second"]


def test_child_events_reach_parent_subscribers() -> None:
    bus = InProcessEventBus()
    seen: list[type[DomainEvent]] = []
    bus.subscribe(Alpha, lambda e: seen.append(type(e)))

    bus.publish([_make(AlphaChild)])

    assert seen == [AlphaChild]


def test_publishing_with_no_subscribers_is_a_noop() -> None:
    bus = InProcessEventBus()
    bus.publish([_make(Alpha)])  # must not raise


def test_failing_handler_is_logged_and_does_not_stop_later_handlers(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bus = InProcessEventBus()
    calls: list[str] = []

    def boom(event: DomainEvent) -> None:
        raise DomainError("BOOM", "handler exploded")

    bus.subscribe(Alpha, boom)
    bus.subscribe(Alpha, lambda e: calls.append("after"))

    with caplog.at_level("ERROR"):
        bus.publish([_make(Alpha)])  # must not raise

    assert calls == ["after"]
    assert any("handler exploded" in r.getMessage() for r in caplog.records)


def test_an_event_with_no_matching_handler_is_ignored() -> None:
    bus = InProcessEventBus()
    bus.subscribe(Alpha, lambda e: None)
    bus.publish([_make(Beta)])  # must not raise
