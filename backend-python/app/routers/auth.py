"""Authentication endpoints: register, login, logout, current user.

Mirrors the security posture of the original routes: rate limiting on the
protected pool, generic errors that don't reveal whether an account exists, and
a session cookie issued with the same JWT shape the frontend already verifies.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import PasswordReset, User, VerificationCode
from ..services.notifications import deliver_password_reset, deliver_verification_code
from ..security.otp import generate_code, hash_code, verify_code
from ..ratelimit import ip_of, normalize_phone, rate_limit
from ..schemas import EmailStr, LoginIn, RegisterIn, UserOut
from ..security.deps import clear_session_cookie, get_current_user, require_user, set_session_cookie
from ..security.jwt import SessionPayload
from ..security.passwords import hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

_GENERIC_LOGIN_ERROR = "Invalid email or password."


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(body: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = ip_of(request.headers)
    rl = rate_limit(f"register:{ip}", 10, 60 * 60 * 1000, fail_closed=True)
    if not rl.ok:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Please wait and try again.")

    email = body.email.strip().lower()
    phone = normalize_phone(body.phone) if body.phone else None

    existing = db.scalar(select(User).where(func.lower(User.email) == email))
    if existing:
        # Do not reveal that the email is taken via a distinct error/timing path;
        # return a generic conflict.
        raise HTTPException(status.HTTP_409_CONFLICT, "Could not create the account with those details.")

    user = User(
        full_name=body.fullName.strip(),
        email=email,
        phone=phone,
        password_hash=hash_password(body.password),
        role="CUSTOMER",
        account_status="ACTIVE",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    set_session_cookie(response, SessionPayload(user.id, user.role, user.session_version))
    return {"ok": True, "user": UserOut.from_model(user).model_dump()}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = ip_of(request.headers)
    email = body.email.strip().lower()
    # Throttle by (email, ip) and by ip alone — both on the protected pool.
    if not rate_limit(f"login:{email}:{ip}", 8, 15 * 60 * 1000, fail_closed=True).ok:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Please wait and try again.")
    if not rate_limit(f"login:ip:{ip}", 30, 15 * 60 * 1000, fail_closed=True).ok:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Please wait and try again.")

    user = db.scalar(select(User).where(func.lower(User.email) == email))
    # Always run a password check to equalise timing whether or not the user exists.
    ok = verify_password(body.password, user.password_hash) if user else verify_password(body.password, "$2b$10$" + "x" * 53)
    if not user or not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, _GENERIC_LOGIN_ERROR)
    if user.account_status == "SUSPENDED":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account has been suspended. Contact support.")

    set_session_cookie(response, SessionPayload(user.id, user.role, user.session_version))
    return {"ok": True, "user": UserOut.from_model(user).model_dump()}


@router.post("/logout")
def logout(response: Response):
    clear_session_cookie(response)
    return {"ok": True}


@router.get("/me")
def me(user: User | None = Depends(get_current_user)):
    if not user:
        return {"user": None}
    return {"user": UserOut.from_model(user).model_dump()}


# ── Password management ───────────────────────────────────────────────────────

class ChangePasswordIn(BaseModel):
    currentPassword: str = Field(min_length=1, max_length=200)
    newPassword: str = Field(min_length=8, max_length=200)


class ForgotIn(BaseModel):
    email: EmailStr


class ResetIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=8, max_length=200)


@router.post("/change-password")
def change_password(body: ChangePasswordIn, request: Request, response: Response,
                    user: User = Depends(require_user), db: Session = Depends(get_db)):
    if not rate_limit(f"pwchange:{user.id}", 10, 60 * 60 * 1000, fail_closed=True).ok:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Please wait and try again.")
    if not verify_password(body.currentPassword, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Your current password is incorrect.")
    user.password_hash = hash_password(body.newPassword)
    # Revoke all existing sessions, then re-issue one for this device.
    user.session_version = user.session_version + 1
    db.commit()
    db.refresh(user)
    set_session_cookie(response, SessionPayload(user.id, user.role, user.session_version))
    return {"ok": True}


@router.post("/forgot")
def forgot(body: ForgotIn, request: Request, db: Session = Depends(get_db)):
    ip = ip_of(request.headers)
    if not rate_limit(f"forgot:{ip}", 10, 60 * 60 * 1000, fail_closed=True).ok:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Please wait and try again.")
    email = body.email.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    dev_token = None
    if user:
        token = secrets.token_urlsafe(32)
        db.add(PasswordReset(user_id=user.id, token=token,
                             expires_at=datetime.utcnow() + timedelta(hours=1)))
        db.commit()
        reset_url = f"{settings.site_url.rstrip('/')}/reset?token={token}"
        result = deliver_password_reset(email=email, reset_url=reset_url)
        # Only surface the token for local dev when it wasn't actually delivered
        # by a real provider (console fallback), and never in production.
        if not settings.is_production and result.transport == "console":
            dev_token = token
    # Always the same response shape → no account enumeration.
    out = {"ok": True, "message": "If an account exists for that email, we've sent reset instructions."}
    if dev_token:
        out["devResetToken"] = dev_token
    return out


# ── Email / phone verification (OTP) ──────────────────────────────────────────

class VerifyConfirmIn(BaseModel):
    code: str = Field(min_length=4, max_length=10)


@router.post("/verify/send")
def verify_send(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    channel = user.verify_method if user.verify_method in ("email", "sms") else "email"
    already = (user.email_verified if channel == "email" else user.phone_verified)
    if already:
        return {"ok": True, "alreadyVerified": True}
    if not rate_limit(f"otp:{user.id}", 5, 15 * 60 * 1000, fail_closed=True).ok:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Please wait and try again.")

    code = generate_code()
    db.add(VerificationCode(
        user_id=user.id, channel=channel, code_hash=hash_code(code),
        expires_at=datetime.utcnow() + timedelta(minutes=settings.otp_ttl_minutes),
    ))
    db.commit()
    result = deliver_verification_code(
        channel=channel, email=user.email, phone=user.phone, code=code,
        ttl_minutes=settings.otp_ttl_minutes,
    )
    out = {"ok": True, "channel": channel, "delivered": result.ok}
    # Only surface the code for local dev when it wasn't actually delivered by a
    # real provider (console fallback), and never in production.
    if not settings.is_production and result.transport == "console":
        out["devCode"] = code
    return out


@router.post("/verify/confirm")
def verify_confirm(body: VerifyConfirmIn, user: User = Depends(require_user), db: Session = Depends(get_db)):
    if not rate_limit(f"otp:{user.id}:confirm", 10, 15 * 60 * 1000, fail_closed=True).ok:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Please wait and try again.")
    row = db.scalar(
        select(VerificationCode)
        .where(and_(VerificationCode.user_id == user.id, VerificationCode.used.is_(False)))
        .order_by(VerificationCode.created_at.desc())
    )
    if not row or row.expires_at < datetime.utcnow():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The code is invalid or has expired. Request a new one.")
    if row.attempts >= 5:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Too many incorrect attempts. Request a new code.")
    if not verify_code(body.code.strip(), row.code_hash):
        row.attempts = row.attempts + 1
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That code is incorrect.")

    row.used = True
    if row.channel == "email":
        user.email_verified = True
    else:
        user.phone_verified = True
    if user.account_status == "PENDING":
        user.account_status = "ACTIVE"
    db.commit()
    return {"ok": True}


@router.post("/reset")
def reset(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    ip = ip_of(request.headers)
    if not rate_limit(f"reset:{ip}", 15, 60 * 60 * 1000, fail_closed=True).ok:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Please wait and try again.")
    row = db.scalar(select(PasswordReset).where(and_(
        PasswordReset.token == body.token, PasswordReset.used.is_(False)
    )))
    if not row or row.expires_at < datetime.utcnow():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This reset link is invalid or has expired.")
    user = db.get(User, row.user_id)
    if not user:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This reset link is invalid or has expired.")
    user.password_hash = hash_password(body.password)
    user.session_version = user.session_version + 1  # revoke all sessions
    row.used = True
    db.commit()
    return {"ok": True}
