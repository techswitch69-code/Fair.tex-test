"""Compact, collision-resistant identifiers — a faithful port of the original
`src/server/db/id.ts` so IDs look the same across the TypeScript and Python
versions of the app.
"""
from __future__ import annotations

import secrets
import time


def _base36(n: int) -> str:
    if n == 0:
        return "0"
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while n > 0:
        n, rem = divmod(n, 36)
        out = digits[rem] + out
    return out


def create_id() -> str:
    """cuid-like id: 'c' + base36(epoch_ms) + 8 random bytes as hex."""
    return "c" + _base36(int(time.time() * 1000)) + secrets.token_hex(8)


def reference(prefix: str = "TX") -> str:
    """Human-facing reference, e.g. 'TX-9F3A1B7C'."""
    return f"{prefix}-{secrets.token_hex(4).upper()}"
