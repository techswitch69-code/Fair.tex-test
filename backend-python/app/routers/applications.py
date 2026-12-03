"""Applications: create an order, list my applications, fetch one by reference.

Pricing is computed on the SERVER from the service's current pricing (incl. live
promotions) and snapshotted onto the order, so a later price change never alters
an existing order. A supplied package MUST belong to the requested service —
without that check a customer could attach a cheaper package's slug to an
expensive service and be charged the lower price (the price-integrity fix carried
over from the TypeScript review).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..domain.pricing import ServicePricing, chargeable_amount
from ..ids import reference as make_reference
from ..models import Application, Invoice, Notification, Package, Service, StatusEvent, User
from ..schemas import ApplicationCreateIn
from ..security.deps import can_access_application, require_user

router = APIRouter(prefix="/api/applications", tags=["applications"])


def _invoice_dict(inv: Invoice | None) -> dict | None:
    if not inv:
        return None
    return {
        "number": inv.number, "amount": inv.amount, "paid": inv.paid,
        "voided": inv.voided,
        "issuedAt": inv.created_at.isoformat() if inv.created_at else None,
        "refundedAt": inv.refunded_at.isoformat() if inv.refunded_at else None,
    }


def _pricing(s: Service) -> ServicePricing:
    return ServicePricing(
        price_mode=s.price_mode, price=s.price, promo_price=s.promo_price,
        promo_ends=s.promo_ends, currency=s.currency, pricing_active=s.pricing_active,
        price_from=s.price_from,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_application(body: ApplicationCreateIn, user: User = Depends(require_user),
                       db: Session = Depends(get_db)):
    service = db.scalar(select(Service).where(Service.slug == body.serviceSlug))
    if not service:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown service")
    # An administrator may deactivate a service; it must then refuse new
    # applications even if a client posts the slug directly.
    if not service.active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "This service is not currently available for new applications.")

    amount = chargeable_amount(_pricing(service)) or 0
    package_id: str | None = None
    if body.packageSlug:
        pkg = db.scalar(select(Package).where(Package.slug == body.packageSlug))
        # The package MUST belong to the requested service.
        if not pkg or pkg.service_id != service.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                "The selected package is not available for this service.")
        package_id = pkg.id
        amount = pkg.price

    ref = make_reference("TX")
    app = Application(
        reference=ref, user_id=user.id, service_id=service.id, package_id=package_id,
        tax_year=body.taxYear, amount=amount, form_data=body.formData or {}, status="SUBMITTED",
    )
    db.add(app)
    db.flush()
    db.add(StatusEvent(application_id=app.id, status="SUBMITTED", note="Application submitted by customer."))
    db.add(Notification(user_id=user.id, title=f"Application {ref} submitted",
                        body=f"Your {service.title} application has been received."))
    db.commit()
    return {"ok": True, "reference": ref}


@router.get("")
def my_applications(user: User = Depends(require_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Application).where(Application.user_id == user.id).order_by(Application.created_at.desc())
    ).all()
    return {"applications": [{
        "reference": a.reference, "status": a.status, "serviceId": a.service_id,
        "packageId": a.package_id, "amount": a.amount, "taxYear": a.tax_year,
        "createdAt": a.created_at.isoformat(),
    } for a in rows]}


@router.get("/{ref}")
def get_application(ref: str, user: User = Depends(require_user), db: Session = Depends(get_db)):
    app = db.scalar(select(Application).where(Application.reference == ref))
    if not app or not can_access_application(user, app):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    invoice = db.scalar(select(Invoice).where(Invoice.application_id == app.id, Invoice.voided == False))  # noqa: E712
    return {
        "reference": app.reference, "status": app.status, "serviceId": app.service_id,
        "packageId": app.package_id, "amount": app.amount, "taxYear": app.tax_year,
        "formData": app.form_data or {},
        "invoice": _invoice_dict(invoice),
        "createdAt": app.created_at.isoformat(), "updatedAt": app.updated_at.isoformat(),
    }


@router.get("/{ref}/invoice")
def get_invoice(ref: str, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """Return the invoice for an application (owner, or admin/assigned staff).

    The frontend renders a printable invoice page from this; there is no public
    access — ownership/role is enforced exactly like the application itself.
    """
    app = db.scalar(select(Application).where(Application.reference == ref))
    if not app or not can_access_application(user, app):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    inv = db.scalar(select(Invoice).where(Invoice.application_id == app.id, Invoice.voided == False))  # noqa: E712
    if not inv:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No invoice yet — it is issued once payment is verified.")
    data = _invoice_dict(inv)
    data["reference"] = app.reference
    data["taxYear"] = app.tax_year
    return data
