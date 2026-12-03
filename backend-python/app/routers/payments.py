"""Customer payment submission — port of the hardened
`src/app/api/applications/[ref]/pay/route.ts`.

Records a PENDING bank-transfer claim (with an optional private, magic-byte
validated receipt) and moves the application to PAYMENT_PENDING. It NEVER marks
a payment PAID — only an admin, after manual verification, can do that.

Hardening preserved from the TypeScript version:
  * ownership + state checks, method allowlist, server-side amount
  * a mandatory valid+active receiving account when any are configured
  * magic-byte receipt validation (not client MIME/extension)
  * a single transaction that LOCKS the application row (SELECT ... FOR UPDATE)
    and re-checks paid/pending/payable state after locking
  * the partial unique index as a concurrency backstop
  * guaranteed receipt cleanup on every rejected/failed/already-pending path
"""
from __future__ import annotations

import logging

from fastapi import (
    APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status,
)
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Application, Notification, Payment, PaymentAccount, StatusEvent, User
from ..storage import (
    MAX_UPLOAD_BYTES, OFFICE_ZIP_MIME, build_key, delete_object, put_object, sniff_mime,
)
from ..security.deps import require_user
from ..services.entitlements import set_entitlement_pending

log = logging.getLogger("pay")
router = APIRouter(prefix="/api/applications", tags=["payments"])

ALLOWED_METHODS = {"bank_transfer"}
RECEIPT_TYPES = {"application/pdf", "image/jpeg", "image/png", "image/webp"}
PAYABLE = {"SUBMITTED", "UNDER_REVIEW", "DOCUMENTS_REQUIRED"}


@router.post("/{ref}/pay")
async def submit_payment(
    ref: str,
    request: Request,
    response: Response,
    method: str = Form("bank_transfer"),
    reference: str | None = Form(None),
    paymentAccountId: str | None = Form(None),
    receipt: UploadFile | None = File(None),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    app = db.scalar(select(Application).where(Application.reference == ref))
    if not app or app.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if app.amount <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No payment is required for this application.")

    if method not in ALLOWED_METHODS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unsupported payment method. Only bank transfer is accepted.")

    txn_ref = (reference or "").strip()[:64] or None
    account_id_raw = (paymentAccountId or "").strip() or None

    # Receiving-account policy (server-enforced).
    active_accounts = db.scalars(select(PaymentAccount.id).where(PaymentAccount.active.is_(True))).all()
    if len(active_accounts) == 0:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Online payment details are not configured yet. Please contact support to complete your payment.",
        )
    if not account_id_raw:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Please select the account you paid to.")
    acc = db.scalar(select(PaymentAccount).where(
        and_(PaymentAccount.id == account_id_raw, PaymentAccount.active.is_(True))
    ))
    if not acc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The selected payment account is not available.")

    # Already fully paid → never create another claim.
    if db.scalar(select(Payment).where(and_(Payment.application_id == app.id, Payment.status == "PAID"))):
        raise HTTPException(status.HTTP_409_CONFLICT, "This application has already been paid.")

    # Idempotent: a pending claim already exists.
    if db.scalar(select(Payment).where(and_(Payment.application_id == app.id, Payment.status == "PENDING"))) \
            or app.status == "PAYMENT_PENDING":
        return {"ok": True, "alreadyPending": True}

    if app.status not in PAYABLE:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "This application cannot accept a payment in its current state.")

    # Optional receipt — validated by MAGIC BYTES, not the client MIME/filename.
    stored = None  # (key, driver, name, mime, size)
    if receipt is not None and (receipt.filename or "") != "":
        buf = await receipt.read()
        if len(buf) == 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "The receipt file is empty.")
        if len(buf) > MAX_UPLOAD_BYTES:
            mb = MAX_UPLOAD_BYTES // 1024 // 1024
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"Receipt too large. Maximum is {mb} MB.")
        sniffed = sniff_mime(buf)
        if not sniffed or sniffed not in RECEIPT_TYPES:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                "Receipt must be a valid PDF or image (JPG, PNG, WebP). The file content did not match an allowed type.",
            )
        key = build_key(app.id, receipt.filename or "receipt")
        driver = put_object(key, buf, sniffed)["driver"]
        stored = {
            "key": key, "driver": driver,
            "name": (receipt.filename or "receipt")[:200], "mime": sniffed, "size": len(buf),
        }

    def _cleanup_receipt() -> None:
        if stored:
            try:
                delete_object(stored["key"], stored["driver"])
            except Exception as err:  # noqa: BLE001
                log.error("receipt cleanup failed: %s", err)

    try:
        # Lock the application row so concurrent submissions cannot race past the
        # duplicate/pending/paid checks or orphan a newly uploaded receipt.
        locked_id = db.scalar(
            select(Application.id).where(Application.id == app.id).with_for_update()
        )
        if not locked_id:
            db.rollback()
            _cleanup_receipt()
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")

        current = db.get(Application, app.id)

        if db.scalar(select(Payment).where(and_(Payment.application_id == app.id, Payment.status == "PAID"))):
            db.rollback()
            _cleanup_receipt()
            raise HTTPException(status.HTTP_409_CONFLICT, "This application has already been paid.")

        pending = db.scalar(select(Payment).where(and_(Payment.application_id == app.id, Payment.status == "PENDING")))
        if pending or current.status == "PAYMENT_PENDING":
            db.rollback()
            _cleanup_receipt()
            return {"ok": True, "alreadyPending": True}

        if current.status not in PAYABLE:
            db.rollback()
            _cleanup_receipt()
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "This application cannot accept a payment in its current state.")

        db.add(Payment(
            application_id=app.id, amount=app.amount, method=method, status="PENDING",
            reference=txn_ref, payment_account_id=acc.id,
            account_snapshot={
                "displayName": acc.display_name, "provider": acc.provider,
                "accountHolder": acc.account_holder, "accountNumber": acc.account_number,
                "iban": acc.iban, "instructions": acc.instructions,
            },
            receipt_key=stored["key"] if stored else None,
            receipt_driver=stored["driver"] if stored else None,
            receipt_name=stored["name"] if stored else None,
            receipt_mime=stored["mime"] if stored else None,
            receipt_size=stored["size"] if stored else None,
        ))
        current.status = "PAYMENT_PENDING"
        db.add(StatusEvent(
            application_id=app.id, status="PAYMENT_PENDING",
            note=(f"Payment marked as sent by customer"
                  f"{f' (ref: {txn_ref})' if txn_ref else ''}"
                  f"{' with a receipt' if stored else ''}. Awaiting verification."),
        ))
        db.add(Notification(
            user_id=app.user_id, title=f"Payment submitted for {app.reference}",
            body="We'll verify your payment and begin processing shortly.",
        ))
        db.commit()
    except IntegrityError:
        # A concurrent submission won the race (partial unique index) — treat as
        # already-pending and clean up our orphaned receipt.
        db.rollback()
        _cleanup_receipt()
        return {"ok": True, "alreadyPending": True}
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        _cleanup_receipt()
        raise

    set_entitlement_pending(db, app.user_id, app.service_id, app.id)
    db.commit()
    return {"ok": True}
