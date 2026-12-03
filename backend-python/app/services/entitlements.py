"""Entitlement helpers — port of the pieces the payment flow relies on."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from ..models import Entitlement


def set_entitlement_pending(db: Session, user_id: str, service_id: str, application_id: str) -> None:
    """Ensure a PAYMENT_PENDING entitlement exists for this user+service+app.

    Idempotent: if one already exists for the application it is left as-is (never
    downgraded from ACTIVE). Mirrors `setEntitlementPending`.
    """
    existing = db.scalar(
        select(Entitlement).where(and_(
            Entitlement.user_id == user_id,
            Entitlement.service_id == service_id,
            Entitlement.application_id == application_id,
        ))
    )
    now = datetime.utcnow()
    if existing:
        if existing.status in ("LOCKED",):
            existing.status = "PAYMENT_PENDING"
            existing.updated_at = now
        return
    db.add(Entitlement(
        user_id=user_id, service_id=service_id, application_id=application_id,
        status="PAYMENT_PENDING", source="PAID",
    ))
