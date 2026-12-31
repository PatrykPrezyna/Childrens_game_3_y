"""Tests for PIN hashing and verification."""

from __future__ import annotations

import pytest
from coloring_kiosk.pin import hash_pin, validate_pin_format, verify_pin


def test_validate_pin_format() -> None:
    assert validate_pin_format("1234")
    assert validate_pin_format("99999999")
    assert not validate_pin_format("123")
    assert not validate_pin_format("123456789")
    assert not validate_pin_format("12ab")
    assert not validate_pin_format("")


def test_hash_and_verify_roundtrip() -> None:
    hashed = hash_pin("2468")
    assert hashed.startswith("scrypt$")
    assert verify_pin("2468", hashed)
    assert not verify_pin("2469", hashed)
    assert not verify_pin("", hashed)


def test_hash_rejects_bad_format() -> None:
    with pytest.raises(ValueError):
        hash_pin("abc")


def test_verify_tolerates_corrupt_hash() -> None:
    assert not verify_pin("1234", "not-a-hash")
    assert not verify_pin("1234", "")
