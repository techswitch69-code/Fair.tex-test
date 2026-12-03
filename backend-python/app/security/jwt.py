"""Session JWTs — a faithful port of the `jose` HS256 tokens in `src/lib/auth.ts`.

The claims (`userId`, `role`, `sessionVersion`, `iat`, `exp`) and the HS256
signature over AUTH_SECRET are identical to the Node implementation, so a token
minted here is accepted by the existing Next.js edge middleware, and vice-versa.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal

import jwt as pyjwt

from ..config import settings

Role = Literal["CUSTOMER", "STAFF", "ADMIN"]

SESSION_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days, matching "7d"


@dataclass
class SessionPayload:
    user_id: str
    role: Role
    session_version: int


def sign_session(payload: SessionPayload) -> str:
    now = int(time.time())
    claims = {
        "userId": payload.user_id,
        "role": payload.role,
        "sessionVersion": payload.session_version,
        "iat": now,
        "exp": now + SESSION_TTL_SECONDS,
    }
    return pyjwt.encode(claims, settings.auth_secret_value, algorithm="HS256")


def verify_session(token: str) -> SessionPayload | None:
    try:
        claims = pyjwt.decode(token, settings.auth_secret_value, algorithms=["HS256"])
    except pyjwt.PyJWTError:
        return None
    sv = claims.get("sessionVersion")
    return SessionPayload(
        user_id=claims.get("userId"),
        role=claims.get("role"),
        session_version=sv if isinstance(sv, int) else 0,
    )
