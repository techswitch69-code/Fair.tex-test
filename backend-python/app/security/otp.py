"""One-time verification codes (email/phone).

Codes are short numeric strings, stored only as an HMAC keyed by OTP_SECRET
(domain-separated from the session secret), and compared in constant time.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets

from ..config import settings

CODE_LENGTH = 6


def generate_code() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(CODE_LENGTH))


def hash_code(code: str) -> str:
    return hmac.new(settings.otp_secret_value.encode("utf-8"), code.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_code(code: str, hashed: str) -> bool:
    return hmac.compare_digest(hash_code(code), hashed or "")
