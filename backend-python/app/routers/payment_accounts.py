"""Active receiving accounts shown to a signed-in customer at checkout.

Returns only safe display fields (never internal flags). Auth-required so the
account list isn't exposed to anonymous callers.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import PaymentAccount, User
from ..security.deps import require_user

router = APIRouter(prefix="/api/payment-accounts", tags=["payment-accounts"])


@router.get("")
def list_accounts(user: User = Depends(require_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(PaymentAccount).where(PaymentAccount.active.is_(True)).order_by(PaymentAccount.priority)
    ).all()
    return {"accounts": [{
        "id": a.id,
        "displayName": a.display_name,
        "provider": a.provider,
        "accountHolder": a.account_holder,
        "accountNumber": a.account_number,
        "iban": a.iban,
        "instructions": a.instructions,
    } for a in rows]}
