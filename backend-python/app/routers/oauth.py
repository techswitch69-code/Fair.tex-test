"""Social login endpoints (Google / Facebook).

The frontend redirects the browser to the provider, receives the code at
<SITE_URL>/oauth/<provider>/callback, then POSTs it here. We exchange the code
server-side, find-or-create the user by verified email, and issue the SAME
session cookie as password login — so everything downstream is unchanged.
"""
from __future__ import annotations

import logging
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from ..schemas import UserOut
from ..security import oauth
from ..security.deps import set_session_cookie
from ..security.jwt import SessionPayload
from ..security.passwords import hash_password

log = logging.getLogger("oauth")
router = APIRouter(prefix="/api/auth/oauth", tags=["oauth"])


class CompleteIn(BaseModel):
    code: str
    redirectUri: str


@router.get("/providers")
def providers():
    """Social providers that are configured (empty list if none)."""
    return {"providers": oauth.enabled_providers()}


@router.get("/{provider}/authorize")
def authorize(provider: str, redirect_uri: str):
    if not oauth.is_enabled(provider):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That sign-in method is not available.")
    state = secrets.token_urlsafe(24)
    return {"authorizeUrl": oauth.authorize_url(provider, redirect_uri, state), "state": state}


@router.post("/{provider}")
def complete(provider: str, body: CompleteIn, request: Request, response: Response,
             db: Session = Depends(get_db)):
    if not oauth.is_enabled(provider):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That sign-in method is not available.")
    try:
        profile = oauth.exchange(provider, body.code, body.redirectUri)
    except Exception as e:  # provider/network/validation failure
        log.warning("oauth exchange failed provider=%s: %s", provider, e)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "We couldn't sign you in with that account.")

    user = db.scalar(select(User).where(func.lower(User.email) == profile.email))
    if not user:
        user = User(
            full_name=(profile.name or profile.email.split("@")[0])[:120],
            email=profile.email,
            phone=None,
            password_hash=hash_password(secrets.token_urlsafe(32)),  # unusable; OAuth-only
            role="CUSTOMER",
            account_status="ACTIVE",
            email_verified=True,  # provider verified the email
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    elif user.account_status != "ACTIVE":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account isn't active. Please contact support.")

    set_session_cookie(response, SessionPayload(user.id, user.role, user.session_version))
    return {"ok": True, "user": UserOut.from_model(user).model_dump()}
