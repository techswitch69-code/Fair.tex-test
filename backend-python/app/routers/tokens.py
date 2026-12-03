"""Access/promo token redemption — port of `src/app/api/tokens/redeem/route.ts`
and the core of `redeemToken`.

Codes are stored HASHED (sha256). Redemption validates the code, its active
window, global and per-user usage caps, and any email restriction, then grants
a matching entitlement — all inside one row-locked transaction so concurrent
redemptions cannot exceed the caps.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import (
    AccessToken, AccessTokenService, Entitlement, TokenRedemption, User,
)
from ..ratelimit import ip_of, rate_limit
from ..schemas import RedeemIn
from ..storage import sha256
from ..security.deps import require_user

router = APIRouter(prefix="/api/tokens", tags=["tokens"])


def _service_ids_for(db: Session, token: AccessToken) -> list[str]:
    ids = list(db.scalars(
        select(AccessTokenService.service_id).where(AccessTokenService.token_id == token.id)
    ).all())
    if not ids and token.service_id:
        ids = [token.service_id]
    return ids


@router.post("/redeem")
def redeem(body: RedeemIn, request: Request, user: User = Depends(require_user),
           db: Session = Depends(get_db)):
    rl = rate_limit(f"redeem:{user.id}:{ip_of(request.headers)}", 15, 15 * 60 * 1000, fail_closed=True)
    if not rl.ok:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Please wait and try again.")

    code = body.code.strip()
    code_hash = sha256(code.encode("utf-8"))

    try:
        token = db.scalar(select(AccessToken).where(AccessToken.code_hash == code_hash).with_for_update())
        now = datetime.utcnow()

        if not token or not token.active:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "This code is not valid.")
        if token.starts_at and token.starts_at > now:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "This code is not active yet.")
        if token.expires_at and token.expires_at < now:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "This code has expired.")
        if token.restrict_email and token.restrict_email.strip().lower() != user.email.strip().lower():
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "This code cannot be redeemed by this account.")
        if token.uses_count >= token.max_uses:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "This code has already been fully redeemed.")

        used_by_user = db.scalar(select(func.count()).select_from(TokenRedemption).where(
            and_(TokenRedemption.token_id == token.id, TokenRedemption.user_id == user.id)
        ))
        if used_by_user >= token.max_per_user:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "You have already redeemed this code.")

        service_ids = _service_ids_for(db, token)
        if not service_ids:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "This code is not linked to any service.")

        expires_at = now + timedelta(days=token.access_days) if token.access_days else None
        granted: list[str] = []
        first_entitlement_id: str | None = None
        for sid in service_ids:
            ent = Entitlement(
                user_id=user.id, service_id=sid, status="ACTIVE", source="TOKEN",
                activated_at=now, expires_at=expires_at,
                note=f"Redeemed code {token.code_hint or ''}".strip(),
            )
            db.add(ent)
            db.flush()
            first_entitlement_id = first_entitlement_id or ent.id
            granted.append(sid)

        token.uses_count += 1
        db.add(TokenRedemption(
            token_id=token.id, user_id=user.id,
            service_id=service_ids[0] if service_ids else None,
            entitlement_id=first_entitlement_id,
        ))
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    return {"ok": True, "type": token.type, "value": token.value, "services": granted}
