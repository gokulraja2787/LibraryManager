"""Unit tests for AuthSession (plan section 4.8) - R13."""

import dataclasses
from datetime import timedelta

from library_manager.domains.auth import AuthSession
from tests.builders import NOW, SESSION_LIFETIME, make_auth_session


def test_valid_just_before_expiry() -> None:
    session = make_auth_session()
    assert session.is_valid(NOW + SESSION_LIFETIME - timedelta(seconds=1)) is True


def test_valid_at_issue_time() -> None:
    assert make_auth_session().is_valid(NOW) is True


def test_invalid_at_exactly_thirty_minutes() -> None:
    assert make_auth_session().is_valid(NOW + timedelta(minutes=30)) is False


def test_invalid_after_expiry() -> None:
    assert make_auth_session().is_valid(NOW + timedelta(minutes=31)) is False


def test_revoked_session_is_invalid_even_when_not_expired() -> None:
    session = make_auth_session(revoked_at=NOW + timedelta(minutes=5))
    assert session.is_valid(NOW + timedelta(minutes=6)) is False


def test_activity_does_not_extend_the_session() -> None:
    """R13: checking validity never moves expires_at, and no method can."""
    session = make_auth_session()
    expires_at = session.expires_at

    for minutes in (1, 10, 29):
        session.is_valid(NOW + timedelta(minutes=minutes))

    assert session.expires_at == expires_at
    public_methods = {
        name
        for name in dir(AuthSession)
        if not name.startswith("_") and callable(getattr(AuthSession, name))
    }
    assert public_methods == {"is_valid"}
    assert {f.name for f in dataclasses.fields(AuthSession)} >= {"expires_at", "revoked_at"}
