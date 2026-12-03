"""Admin — issue & manage access keys (tokens).

An access key unlocks a service for the customer who redeems it. The plaintext
code is shown to the admin ONCE on creation (only its hash is stored), so the
admin can hand it to the customer after their payment is confirmed. Redemption
itself is handled by /api/tokens/redeem (already hardened).
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..ids import create_id
from ..models import AccessToken, AccessTokenService, Service, TokenRedemption, User
from ..security.deps import require_admin
from ..services.audit import record_audit
from ..storage import sha256

router = APIRouter(prefix="/api/admin/tokens", tags=["admin-tokens"])


class TokenCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    serviceIds: list[str] = Field(min_length=1)
    accessDays: int | None = Field(default=None, ge=1, le=3650)
    maxUses: int = Field(default=1, ge=1, le=100000)
    maxPerUser: int = Field(default=1, ge=1, le=1000)
    expiresInDays: int | None = Field(default=None, ge=1, le=3650)
    restrictEmail: str | None = Field(default=None, max_length=200)


def _gen_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no ambiguous chars
    block = lambda: "".join(secrets.choice(alphabet) for _ in range(4))
    return f"FTX-{block()}-{block()}"


@router.get("")
def list_tokens(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(AccessToken).order_by(AccessToken.created_at.desc())).all()
    out = []
    for t in rows:
        svc = db.get(Service, t.service_id) if t.service_id else None
        link_ids = list(db.scalars(
            select(AccessTokenService.service_id).where(AccessTokenService.token_id == t.id)).all())
        if not link_ids and t.service_id:
            link_ids = [t.service_id]
        names = [s.title for s in (db.get(Service, sid) for sid in link_ids) if s]
        out.append({
            "id": t.id, "name": t.name, "hint": t.code_hint, "active": t.active,
            "serviceNames": ", ".join(names) if names else "—",
            "maxUses": t.max_uses, "usesCount": t.uses_count, "maxPerUser": t.max_per_user,
            "accessDays": t.access_days, "restrictEmail": t.restrict_email,
            "expiresAt": t.expires_at.isoformat() if t.expires_at else None,
        })
    return {"tokens": out}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_token(body: TokenCreateIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    # de-duplicate while preserving order, and validate every service
    seen: list[str] = []
    services = []
    for sid in body.serviceIds:
        if sid in seen:
            continue
        svc = db.get(Service, sid)
        if not svc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose valid services.")
        seen.append(sid)
        services.append(svc)
    if not services:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose at least one service.")

    # generate a unique code
    for _ in range(6):
        code = _gen_code()
        code_hash = sha256(code.encode("utf-8"))
        if not db.scalar(select(AccessToken.id).where(AccessToken.code_hash == code_hash)):
            break
    else:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not generate a unique code.")

    expires_at = datetime.utcnow() + timedelta(days=body.expiresInDays) if body.expiresInDays else None
    token = AccessToken(
        id=create_id(), name=body.name.strip(), code_hash=code_hash, code_hint=code[-4:],
        type="FREE_ACCESS", value=0, service_id=services[0].id, access_days=body.accessDays,
        max_uses=body.maxUses, max_per_user=body.maxPerUser, expires_at=expires_at,
        restrict_email=(body.restrictEmail or "").strip().lower() or None, active=True,
    )
    db.add(token)
    db.flush()
    for svc in services:
        db.add(AccessTokenService(id=create_id(), token_id=token.id, service_id=svc.id))
    record_audit(db, actor=admin, action="token.create", entity_type="access_token",
                 entity_id=token.id, detail={"name": token.name, "hint": token.code_hint,
                                             "serviceIds": seen, "maxUses": token.max_uses})
    db.commit()
    names = ", ".join(s.title for s in services)
    # Return the plaintext code ONCE — it is not stored and cannot be retrieved again.
    return {"id": token.id, "code": code, "hint": token.code_hint, "serviceTitle": names}


@router.post("/{token_id}/revoke")
def revoke_token(token_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    token = db.get(AccessToken, token_id)
    if not token:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    token.active = False
    record_audit(db, actor=admin, action="token.revoke", entity_type="access_token",
                 entity_id=token.id, detail={"name": token.name})
    db.commit()
    return {"ok": True}
