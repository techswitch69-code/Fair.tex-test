"""Admin payment review — ports of verify-payment / reject-payment.

ADMIN only. Each action locks the application row so verify and reject are
serialised: only one wins, the other sees the committed outcome. Verify creates
exactly one invoice (DB unique index backstop) and activates the entitlement;
it is the ONLY path that marks a payment PAID.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..ids import reference as make_reference
from ..models import Application, Entitlement, Invoice, Notification, Payment, StatusEvent, User
from ..schemas import RejectPaymentIn
from ..security.deps import require_admin
from ..services.audit import record_audit

router = APIRouter(prefix="/api/admin/applications", tags=["admin-payments"])


@router.post("/{ref}/verify-payment")
def verify_payment(ref: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    app = db.scalar(select(Application).where(Application.reference == ref))
    if not app:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")

    try:
        db.scalar(select(Application.id).where(Application.id == app.id).with_for_update())

        existing_invoice = db.scalar(select(Invoice).where(Invoice.application_id == app.id))
        if existing_invoice:
            db.rollback()
            return {"ok": True, "alreadyVerified": True}

        pending = db.scalar(
            select(Payment).where(and_(Payment.application_id == app.id, Payment.status == "PENDING"))
            .order_by(Payment.created_at.desc())
        )
        if not pending:
            db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, "There is no pending payment claim to verify.")

        now = datetime.utcnow()
        pending.status = "PAID"
        pending.reviewed_by_admin_id = admin.id
        pending.reviewed_at = now

        db.add(Invoice(number=make_reference("INV"), application_id=app.id, amount=pending.amount, paid=True))

        current = db.get(Application, app.id)
        current.status = "PROCESSING"
        current.updated_at = now
        db.add(StatusEvent(application_id=app.id, status="PROCESSING",
                           note="Payment verified by admin. Processing started.", by_admin=True))
        db.add(Notification(user_id=app.user_id, title=f"Payment verified for {app.reference}",
                            body="Your payment has been verified and we've started processing your application."))

        # Activate the entitlement tied to this application, if present.
        ent = db.scalar(select(Entitlement).where(Entitlement.application_id == app.id))
        if ent:
            ent.status = "ACTIVE"
            ent.activated_at = now
            ent.payment_id = pending.id
            ent.updated_at = now

        record_audit(db, actor=admin, action="payment.verify", entity_type="application",
                     entity_id=app.id, detail={"reference": app.reference, "amount": pending.amount,
                                               "paymentId": pending.id})
        db.commit()
    except IntegrityError:
        # Concurrent verify created the invoice first.
        db.rollback()
        return {"ok": True, "alreadyVerified": True}
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise
    return {"ok": True}


@router.post("/{ref}/reject-payment")
def reject_payment(ref: str, body: RejectPaymentIn, admin: User = Depends(require_admin),
                   db: Session = Depends(get_db)):
    reason = body.reason.strip()
    app = db.scalar(select(Application).where(Application.reference == ref))
    if not app:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")

    db.scalar(select(Application.id).where(Application.id == app.id).with_for_update())

    # Never reject an already-verified payment (invoice exists = verified/paid).
    if db.scalar(select(Invoice).where(Invoice.application_id == app.id)):
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "This payment has already been verified and cannot be rejected.")

    pending = db.scalar(
        select(Payment).where(and_(Payment.application_id == app.id, Payment.status == "PENDING"))
        .order_by(Payment.created_at.desc())
    )
    if not pending:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "There is no pending payment claim to reject.")

    now = datetime.utcnow()
    pending.status = "REJECTED"
    pending.rejection_reason = reason
    pending.reviewed_by_admin_id = admin.id
    pending.reviewed_at = now

    current = db.get(Application, app.id)
    current.status = "UNDER_REVIEW"
    current.updated_at = now
    db.add(StatusEvent(application_id=app.id, status="UNDER_REVIEW",
                       note=f"Payment claim rejected: {reason}", by_admin=True))
    db.add(Notification(user_id=app.user_id, title=f"Payment not verified for {app.reference}",
                        body=f"We couldn't verify your payment: {reason} Please check the details and submit again."))
    record_audit(db, actor=admin, action="payment.reject", entity_type="application",
                 entity_id=app.id, detail={"reference": app.reference, "reason": reason,
                                           "paymentId": pending.id})
    db.commit()
    return {"ok": True}
