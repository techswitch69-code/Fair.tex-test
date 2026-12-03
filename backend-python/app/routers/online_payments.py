"""Online payment gateways (JazzCash, Easypaisa, …) — hosted-checkout flow.

Flow:
  1. POST /api/applications/{ref}/pay/online {provider}  -> creates a PENDING
     payment and returns a signed hosted-checkout form the browser auto-submits.
  2. The provider redirects/POSTs back to /api/payments/{provider}/callback with
     a signed result. We RE-VERIFY the signature and only then confirm the
     payment (idempotently), mirroring the admin verify-payment pipeline.

A payment is confirmed ONLY when the provider's signature verifies AND the status
is success. Anything else leaves the claim PENDING for manual review.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..ids import reference as make_reference
from ..models import (
    Application, Entitlement, Invoice, Notification, Payment, StatusEvent, User,
)
from ..payments import enabled_gateways, get_gateway
from ..security.deps import require_user
from ..services.entitlements import set_entitlement_pending

log = logging.getLogger("pay.online")
router = APIRouter(prefix="/api", tags=["online-payments"])

PAYABLE = {"SUBMITTED", "UNDER_REVIEW", "DOCUMENTS_REQUIRED", "PAYMENT_PENDING"}


class InitiateIn(BaseModel):
    provider: str


@router.get("/payments/methods")
def list_methods():
    """Online methods that are actually configured (empty list if none)."""
    return {"methods": [g.info() for g in enabled_gateways()]}


@router.post("/applications/{ref}/pay/online")
def initiate(ref: str, body: InitiateIn, request: Request,
             user: User = Depends(require_user), db: Session = Depends(get_db)):
    gw = get_gateway(body.provider)
    if not gw:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That payment method is not available.")

    app = db.scalar(select(Application).where(Application.reference == ref))
    if not app or app.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if app.amount <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No payment is required for this application.")
    if app.status not in PAYABLE:
        raise HTTPException(status.HTTP_409_CONFLICT, "This application is not awaiting payment.")
    if db.scalar(select(Invoice).where(Invoice.application_id == app.id)):
        raise HTTPException(status.HTTP_409_CONFLICT, "This application is already paid.")

    order_ref = "T" + datetime.now().strftime("%y%m%d%H%M%S") + secrets.token_hex(2)

    payment = Payment(
        application_id=app.id, amount=app.amount, method=f"online_{gw.code}",
        status="PENDING", reference=order_ref,
        account_snapshot={"provider": gw.code, "channel": "hosted_checkout"},
    )
    db.add(payment)
    app.status = "PAYMENT_PENDING"
    app.updated_at = datetime.utcnow()
    db.add(StatusEvent(application_id=app.id, status="PAYMENT_PENDING",
                       note=f"Online payment started via {gw.label}."))
    set_entitlement_pending(db, app.user_id, app.service_id, app.id)
    db.commit()

    base = (settings.site_url or "http://localhost:3000").rstrip("/")
    # Gateways redirect the customer here after they pay; we verify + confirm there.
    return_url = f"{base}/api/payments/{gw.code}/callback"
    checkout = gw.build_checkout(
        order_ref=order_ref, amount_pkr=int(app.amount), return_url=return_url,
        description=f"FairTax application {app.reference}",
        customer_email=getattr(user, "email", None),
        customer_mobile=getattr(user, "phone", None),
    )
    return {"actionUrl": checkout.action_url, "method": checkout.method,
            "fields": checkout.fields, "orderRef": order_ref}


async def _callback(provider: str, request: Request, db: Session):
    gw = get_gateway(provider)
    base = (settings.site_url or "http://localhost:3000").rstrip("/")
    data: dict[str, str] = {}
    try:
        form = await request.form()
        data = {k: str(v) for k, v in form.items()}
    except Exception:
        data = {}
    if not data:
        data = {k: v for k, v in request.query_params.items()}

    failed = RedirectResponse(f"{base}/dashboard?payment=failed", status_code=303)
    if not gw:
        return failed

    result = gw.verify_callback(data)
    payment = None
    if result.order_ref:
        payment = db.scalar(select(Payment).where(Payment.reference == result.order_ref))
    if not payment:
        log.warning("online callback: unknown order_ref=%s provider=%s", result.order_ref, provider)
        return failed

    app = db.get(Application, payment.application_id)
    app_ref = app.reference if app else None
    ok_url = f"{base}/dashboard/applications/{app_ref}?paid=1" if app_ref else f"{base}/dashboard?paid=1"
    bad_url = f"{base}/dashboard/applications/{app_ref}?payment=failed" if app_ref else failed.headers["location"]

    if not (result.ok and result.success):
        log.info("online payment not confirmed: ref=%s ok=%s status=%s",
                 result.order_ref, result.ok, result.raw_status)
        return RedirectResponse(bad_url, status_code=303)

    # Signature verified AND success — confirm idempotently (mirrors admin verify).
    try:
        db.scalar(select(Application.id).where(Application.id == app.id).with_for_update())
        if db.scalar(select(Invoice).where(Invoice.application_id == app.id)):
            db.rollback()
            return RedirectResponse(ok_url, status_code=303)
        if payment.status == "PENDING":
            now = datetime.utcnow()
            payment.status = "PAID"
            payment.reviewed_at = now
            snap = dict(payment.account_snapshot or {})
            snap["gateway_txn"] = result.gateway_txn
            payment.account_snapshot = snap
            db.add(Invoice(number=make_reference("INV"), application_id=app.id,
                           amount=payment.amount, paid=True))
            current = db.get(Application, app.id)
            current.status = "PROCESSING"
            current.updated_at = now
            db.add(StatusEvent(application_id=app.id, status="PROCESSING",
                               note=f"Online payment confirmed via {gw.label}. Processing started."))
            db.add(Notification(user_id=app.user_id, title=f"Payment received for {app.reference}",
                                body="Your online payment was confirmed and we've started processing your application."))
            ent = db.scalar(select(Entitlement).where(Entitlement.application_id == app.id))
            if ent:
                ent.status = "ACTIVE"
                ent.activated_at = now
                ent.payment_id = payment.id
                ent.updated_at = now
            db.commit()
    except IntegrityError:
        db.rollback()
    except Exception:
        db.rollback()
        raise
    return RedirectResponse(ok_url, status_code=303)


@router.post("/payments/{provider}/callback")
async def callback_post(provider: str, request: Request, db: Session = Depends(get_db)):
    return await _callback(provider, request, db)


@router.get("/payments/{provider}/callback")
async def callback_get(provider: str, request: Request, db: Session = Depends(get_db)):
    return await _callback(provider, request, db)
