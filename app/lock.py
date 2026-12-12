"""锁屏 PIN：只存 PBKDF2 哈希，不存明文。"""

import hashlib
import hmac
import secrets

PBKDF2_ITERATIONS = 120_000
_ALGO = "pbkdf2_sha256"


def is_valid_pin(pin):
    pin = (pin or "").strip()
    return 4 <= len(pin) <= 8 and pin.isdigit()


def hash_pin(pin, iterations=PBKDF2_ITERATIONS):
    pin = (pin or "").strip()
    if not pin:
        return ""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt.encode("ascii"), iterations)
    return "%s$%d$%s$%s" % (_ALGO, iterations, salt, digest.hex())


def verify_pin(pin, stored):
    """校验 PIN；stored 为空表示未设置，任何 PIN 都不通过。"""
    pin = (pin or "").strip()
    stored = (stored or "").strip()
    if not pin or not stored:
        return False
    try:
        algo, iterations, salt, expected = stored.split("$", 3)
        if algo != _ALGO:
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", pin.encode("utf-8"), salt.encode("ascii"), int(iterations)
        )
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, TypeError):
        return False
