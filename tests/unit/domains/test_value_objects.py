"""Unit tests for the value objects in domains/common.py (plan section 4.1)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from library_manager.domains.common import Barcode, Email, Isbn, Phone, RuleViolation

# ---------------------------------------------------------------------------
# Isbn
# ---------------------------------------------------------------------------


def test_isbn_accepts_valid_isbn13() -> None:
    assert Isbn("9780261102217").value == "9780261102217"


def test_isbn_accepts_valid_isbn10_and_normalises_to_isbn13() -> None:
    assert Isbn("0451524934").value == "9780451524935"


def test_isbn_accepts_isbn10_with_x_check_digit() -> None:
    assert Isbn("123456789X").value == "9781234567897"


def test_isbn_strips_hyphens_and_spaces() -> None:
    assert Isbn("978-0-261-10221-7").value == "9780261102217"
    assert Isbn("978 0261 10221 7").value == "9780261102217"
    assert Isbn("0-451-52493-4").value == "9780451524935"


def test_isbn_normalisation_is_idempotent() -> None:
    original = Isbn("0-451-52493-4")
    assert Isbn(original.value).value == original.value


@given(st.integers(min_value=0, max_value=10**9 - 1))
def test_isbn_property_normalising_twice_equals_normalising_once(number: int) -> None:
    base12 = f"978{number:09d}"
    total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(base12))
    check = str((10 - total % 10) % 10)
    raw = base12 + check
    once = Isbn(raw).value
    assert Isbn(once).value == once


@pytest.mark.parametrize(
    "raw",
    [
        "9780451524930",  # bad ISBN-13 checksum
        "0451524930",  # bad ISBN-10 checksum
        "978045152493",  # 12 characters
        "97804515249351",  # 14 characters
        "978045152493A",  # letter in an ISBN-13
        "045152493A",  # letter in a non-check position
        "045152493X1",  # 11 characters
        "",  # empty
        "   ",  # only separators
    ],
)
def test_isbn_rejects_invalid_input(raw: str) -> None:
    with pytest.raises(RuleViolation) as excinfo:
        Isbn(raw)
    assert excinfo.value.code == "VALIDATION_ERROR"


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------


def test_email_lowercases_the_value() -> None:
    assert Email("Foo@Example.COM").value == "foo@example.com"


@pytest.mark.parametrize(
    "raw",
    [
        "foo.example.com",  # missing @
        "foo@bar@baz.com",  # two @
        "foo@",  # missing domain
        "@example.com",  # missing local part
        "foo@example",  # domain without a dot
        "foo bar@example.com",  # embedded space
        "foo@example.com ",  # trailing space
        "",
    ],
)
def test_email_rejects_invalid_input(raw: str) -> None:
    with pytest.raises(RuleViolation) as excinfo:
        Email(raw)
    assert excinfo.value.code == "VALIDATION_ERROR"


# ---------------------------------------------------------------------------
# Barcode
# ---------------------------------------------------------------------------


def test_barcode_uppercases_the_value() -> None:
    assert Barcode("ab-12").value == "AB-12"


def test_barcode_accepts_boundary_lengths() -> None:
    assert Barcode("AB12").value == "AB12"
    assert Barcode("A" * 32).value == "A" * 32


@pytest.mark.parametrize(
    "raw",
    [
        "AB1",  # 3 characters
        "A" * 33,  # 33 characters
        "AB_12",  # underscore
        "AB 12",  # space
        "AB+12",  # plus
        "",
    ],
)
def test_barcode_rejects_invalid_input(raw: str) -> None:
    with pytest.raises(RuleViolation) as excinfo:
        Barcode(raw)
    assert excinfo.value.code == "VALIDATION_ERROR"


# ---------------------------------------------------------------------------
# Phone
# ---------------------------------------------------------------------------


def test_phone_accepts_valid_numbers() -> None:
    assert Phone("+14155552671").value == "+14155552671"
    assert Phone("1234567").value == "1234567"
    assert Phone("123456789012345").value == "123456789012345"


@pytest.mark.parametrize(
    "raw",
    [
        "123456",  # 6 digits
        "1234567890123456",  # 16 digits
        "01234567",  # leading zero
        "+01234567",  # leading zero after +
        "12-34-5678",  # dashes are not allowed
        "12a4567",  # letter
        "",
    ],
)
def test_phone_rejects_invalid_input(raw: str) -> None:
    with pytest.raises(RuleViolation) as excinfo:
        Phone(raw)
    assert excinfo.value.code == "VALIDATION_ERROR"
