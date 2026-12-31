"""PIN hashing and verification (stdlib scrypt)."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

_PIN_RE = re.compile(r"^\d{4,8}$")
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_DKLEN = 32


def validate_pin_format(pin: str) -> bool:
    """Return True if pin is 4–8 digits."""
    return bool(_PIN_RE.match(pin))


def hash_pin(pin: str) -> str:
    """Hash a PIN for durable storage."""
    if not validate_pin_format(pin):
        raise ValueError("PIN must be 4 to 8 digits")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        pin.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_DKLEN,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_pin(pin: str, pin_hash: str) -> bool:
    """Check a PIN against a stored scrypt hash."""
    if not pin or not pin_hash:
        return False
    try:
        algo, n_s, r_s, p_s, salt_hex, digest_hex = pin_hash.split("$")
        if algo != "scrypt":
            return False
        digest = hashlib.scrypt(
            pin.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(bytes.fromhex(digest_hex)),
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False
