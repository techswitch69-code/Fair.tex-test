"""Password hashing — bcrypt at cost factor 10, matching the original
`bcrypt.hash(pw, 10)` so existing password hashes remain verifiable.
"""
from __future__ import annotations

import bcrypt

_ROUNDS = 10


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode("utf-8"), bcrypt.gensalt(rounds=_ROUNDS)).decode("utf-8")


def verify_password(pw: str, hashed: str) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(pw.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False
