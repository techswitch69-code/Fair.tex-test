"""Authentication dependencies and session-cookie helpers.

`get_current_user` is the single server-side enforcement point every protected
route flows through — it re-checks the user's `session_version` and suspension
on every request, so revocation (password reset/change, admin suspension) is
honoured everywhere, exactly like the original `getCurrentUser`.
"""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import SESSION_COOKIE, settings
from ..database import get_db
from ..models import User
from .jwt import SessionPayload, sign_session

SESSION_MAX_AGE = 60 * 60 * 24 * 7


def set_session_cookie(response: Response, payload: SessionPayload) -> None:
    token = sign_session(payload)
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
        max_age=SESSION_MAX_AGE,
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    """Resolve the signed-in user, or None. Enforces revocation + suspension."""
    from .jwt import verify_session  # local import avoids cycle at import time

    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    session = verify_session(token)
    if not session or not session.user_id:
        return None
    user = db.get(User, session.user_id)
    if not user:
        return None
    # Revocation: a token minted before session_version was bumped is invalid.
    if session.session_version != user.session_version:
        return None
    # A suspended account is treated as logged out everywhere, immediately.
    if user.account_status == "SUSPENDED":
        return None
    return user


def require_user(user: User | None = Depends(get_current_user)) -> User:
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    return user


def require_admin(user: User = Depends(require_user)) -> User:
    if user.role != "ADMIN":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return user


def require_staff_or_admin(user: User = Depends(require_user)) -> User:
    if user.role not in ("STAFF", "ADMIN"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return user


def can_access_application(user: User, app) -> bool:
    """Owner, ADMIN, or STAFF explicitly assigned to the application."""
    if user.role == "ADMIN":
        return True
    if app.user_id == user.id:
        return True
    if user.role == "STAFF" and app.assigned_to_id == user.id:
        return True
    return False
