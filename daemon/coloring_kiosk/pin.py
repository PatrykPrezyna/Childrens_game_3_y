"""PIN hashing and verification (bcrypt)."""

from __future__ import annotations

import re

import bcrypt

_PIN_RE = re.compile(r"^\d{4,8}$")


def validate_pin_format(pin: str) -> bool:
    """Return True if pin is 4–8 digits."""
    return bool(_PIN_RE.match(pin))


def hash_pin(pin: str) -> str:
    """Hash a PIN for durable storage."""
    if not validate_pin_format(pin):
        raise ValueError("PIN must be 4 to 8 digits")
    hashed = bcrypt.hashpw(pin.encode("utf-8"), bcrypt.gensalt(rounds=12))
    return hashed.decode("ascii")


def verify_pin(pin: str, pin_hash: str) -> bool:
    """Check a PIN against a stored bcrypt hash."""
    if not pin or not pin_hash:
        return False
    try:
        return bcrypt.checkpw(pin.encode("utf-8"), pin_hash.encode("ascii"))
    except (ValueError, TypeError):
        return False
