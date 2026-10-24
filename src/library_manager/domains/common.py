"""Core domain types: role, error hierarchy, and value objects.

Pure Python by design; import-linter forbids framework imports here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum


class Role(StrEnum):
    """The two account roles of the library system."""

    LIBRARIAN = "librarian"
    MEMBER = "member"


class DomainError(Exception):
    """Base class for all domain errors.

    Carries a machine-readable ``code`` (see 03-dtos section 11) and a
    human-readable ``detail``. Only the API layer maps these to HTTP.
    """

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


class NotFound(DomainError):
    """The requested resource does not exist (maps to 404)."""


class Forbidden(DomainError):
    """The actor is not allowed to perform the action (maps to 403)."""


class Conflict(DomainError):
    """The request is valid but the current state does not allow it (maps to 409)."""


class RuleViolation(DomainError):
    """A business rule or validation rule was violated."""


class Unauthenticated(DomainError):
    """The caller is not authenticated or the session is invalid (maps to 401)."""


def _invalid(message: str) -> RuleViolation:
    return RuleViolation("VALIDATION_ERROR", message)


_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_BARCODE_PATTERN = re.compile(r"^[A-Z0-9-]{4,32}$")
_PHONE_PATTERN = re.compile(r"^\+?[1-9][0-9]{6,14}$")


@dataclass(frozen=True)
class Email:
    """A lower-cased email address with a basic format check."""

    value: str

    def __post_init__(self) -> None:
        lowered = self.value.lower()
        if not _EMAIL_PATTERN.match(lowered):
            raise _invalid(f"Invalid email address: {self.value!r}")
        object.__setattr__(self, "value", lowered)


@dataclass(frozen=True)
class Barcode:
    """An upper-cased copy barcode: 4 to 32 characters of A-Z, 0-9, -."""

    value: str

    def __post_init__(self) -> None:
        upper = self.value.upper()
        if not _BARCODE_PATTERN.match(upper):
            raise _invalid(f"Invalid barcode: {self.value!r}")
        object.__setattr__(self, "value", upper)


@dataclass(frozen=True)
class Phone:
    """A phone number: optional leading +, 7 to 15 digits, no leading 0."""

    value: str

    def __post_init__(self) -> None:
        if not _PHONE_PATTERN.match(self.value):
            raise _invalid(f"Invalid phone number: {self.value!r}")


def _isbn13_check_digit(base12: str) -> str:
    total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(base12))
    return str((10 - total % 10) % 10)


def _is_valid_isbn13(digits: str) -> bool:
    return sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits)) % 10 == 0


def _is_valid_isbn10(raw: str) -> bool:
    if raw[-1] == "X":
        body = raw[:-1]
        if not body.isdigit():
            return False
        digits: list[int] = [int(d) for d in body] + [10]
    else:
        if not raw.isdigit():
            return False
        digits = [int(d) for d in raw]
    return sum(d * (10 - i) for i, d in enumerate(digits)) % 11 == 0


@dataclass(frozen=True)
class Isbn:
    """An ISBN normalised to its ISBN-13 form (13 digits, no separators).

    Accepts ISBN-13 or ISBN-13-prefixed ISBN-10 input with or without
    hyphens and spaces.
    """

    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", self._normalise(self.value))

    @staticmethod
    def _normalise(raw: str) -> str:
        digits = raw.replace("-", "").replace(" ", "")
        if len(digits) == 13:
            if not digits.isdigit() or not _is_valid_isbn13(digits):
                raise _invalid(f"Invalid ISBN: {raw!r}")
            return digits
        if len(digits) == 10:
            if not _is_valid_isbn10(digits):
                raise _invalid(f"Invalid ISBN: {raw!r}")
            base12 = "978" + digits[:9]
            return base12 + _isbn13_check_digit(base12)
        raise _invalid(f"Invalid ISBN: {raw!r}")
