"""Admin read endpoints: overview stats, applications, application detail,
consultations, and secure receipt download. ADMIN only.

Payment verify/reject live in admin_payments.py. These endpoints give the admin
UI the data it needs, all guarded by require_admin and validated server-side.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..ids import create_id as _mk_id

from ..database import get_db
from ..models import (
    Application, AuditLog, Consultation, ContactMessage, Document, Invoice, Package, Payment,
    PaymentAccount, Service, StatusEvent, TaxSlab, TaxYear, User,
)
from ..security.deps import require_admin
from ..storage import get_object

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/overview")
def overview(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    status_counts = dict(
        db.execute(select(Application.status, func.count()).group_by(Application.status)).all()
    )
    pending_payments = db.scalar(select(func.count()).select_from(Payment).where(Payment.status == "PENDING")) or 0
    new_consults = db.scalar(select(func.count()).select_from(Consultation).where(Consultation.status == "NEW")) or 0
    contact_messages = db.scalar(select(func.count()).select_from(ContactMessage)) or 0
    users = db.scalar(select(func.count()).select_from(User)) or 0
    revenue = db.scalar(
        select(func.coalesce(func.sum(Invoice.amount), 0)).where(Invoice.voided.is_(False))
    ) or 0
    return {
        "applications": sum(status_counts.values()),
        "byStatus": status_counts,
        "pendingPayments": pending_payments,
        "newConsultations": new_consults,
        "contactMessages": contact_messages,
        "users": users,
        "revenue": int(revenue),
    }


@router.get("/applications")
def applications(status_filter: str | None = None, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    stmt = (
        select(Application, User.email, User.full_name, Service.title)
        .join(User, User.id == Application.user_id)
        .join(Service, Service.id == Application.service_id)
        .order_by(Application.created_at.desc())
    )
    if status_filter:
        stmt = stmt.where(Application.status == status_filter)
    rows = db.execute(stmt).all()
    return {"applications": [{
        "reference": a.reference, "status": a.status, "amount": a.amount,
        "taxYear": a.tax_year, "createdAt": a.created_at.isoformat(),
        "userEmail": email, "userName": name, "serviceTitle": title,
    } for a, email, name, title in rows]}


@router.get("/applications/{ref}")
def application_detail(ref: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    app = db.scalar(select(Application).where(Application.reference == ref))
    if not app:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    user = db.get(User, app.user_id)
    service = db.get(Service, app.service_id)
    payments = db.scalars(
        select(Payment).where(Payment.application_id == app.id).order_by(Payment.created_at.desc())
    ).all()
    events = db.scalars(
        select(StatusEvent).where(StatusEvent.application_id == app.id).order_by(StatusEvent.created_at.desc())
    ).all()
    invoice = db.scalar(select(Invoice).where(Invoice.application_id == app.id))
    docs = db.scalars(
        select(Document).where(Document.application_id == app.id).order_by(Document.uploaded_at.desc())
    ).all()
    return {
        "reference": app.reference, "status": app.status, "amount": app.amount,
        "taxYear": app.tax_year, "createdAt": app.created_at.isoformat(),
        "formData": app.form_data or {},
        "user": {"name": user.full_name if user else None, "email": user.email if user else None,
                 "phone": user.phone if user else None},
        "service": service.title if service else None,
        "invoiceNumber": invoice.number if invoice else None,
        "payments": [{
            "id": p.id, "status": p.status, "amount": p.amount, "method": p.method,
            "reference": p.reference, "receiptName": p.receipt_name,
            "hasReceipt": bool(p.receipt_key), "createdAt": p.created_at.isoformat(),
            "rejectionReason": p.rejection_reason,
        } for p in payments],
        "events": [{"status": e.status, "note": e.note, "byAdmin": e.by_admin,
                    "createdAt": e.created_at.isoformat()} for e in events],
        "documents": [{"id": d.id, "fileName": d.file_name, "sizeBytes": d.size_bytes,
                       "uploadedAt": d.uploaded_at.isoformat()} for d in docs],
    }


# ── Services & pricing management ─────────────────────────────────────────────

_PRICE_MODES = {"fixed", "from", "free", "quote"}


class ServiceIn(BaseModel):
    slug: str = Field(min_length=2, max_length=80)
    title: str = Field(min_length=2, max_length=160)
    category: str = Field(default="Business", max_length=60)
    shortDesc: str = Field(min_length=2, max_length=300)
    description: str = Field(default="", max_length=4000)
    priceMode: str = Field(default="from")
    price: int | None = None
    promoPrice: int | None = None
    currency: str = Field(default="PKR", max_length=8)
    active: bool = True
    sortOrder: int = 0
    requirements: list[str] = Field(default_factory=list)
    completionTime: str | None = Field(default=None, max_length=120)


def _service_out(s: Service) -> dict:
    return {
        "id": s.id, "slug": s.slug, "title": s.title, "category": s.category,
        "shortDesc": s.short_desc, "description": s.description,
        "priceMode": s.price_mode, "price": s.price, "promoPrice": s.promo_price,
        "currency": s.currency, "active": s.active, "sortOrder": s.sort_order,
        "requirements": s.requirements or [], "completionTime": s.completion_time,
    }


def _validate(body: ServiceIn) -> None:
    if body.priceMode not in _PRICE_MODES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "priceMode must be fixed, from, free or quote.")
    if body.price is not None and body.price < 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Price cannot be negative.")


@router.get("/services")
def admin_services(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Service).order_by(Service.sort_order, Service.title)).all()
    return {"services": [_service_out(s) for s in rows]}


@router.get("/services/{service_id}")
def admin_service(service_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = db.get(Service, service_id)
    if not s:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return _service_out(s)


@router.post("/services", status_code=status.HTTP_201_CREATED)
def create_service(body: ServiceIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    _validate(body)
    if db.scalar(select(Service).where(Service.slug == body.slug)):
        raise HTTPException(status.HTTP_409_CONFLICT, "A service with that slug already exists.")
    s = Service(
        id=_mk_id(), slug=body.slug, title=body.title, category=body.category,
        short_desc=body.shortDesc, description=body.description or body.shortDesc,
        price_mode=body.priceMode, price=body.price, promo_price=body.promoPrice,
        currency=body.currency, active=body.active, sort_order=body.sortOrder,
        requirements=[r.strip() for r in body.requirements if r.strip()],
        completion_time=(body.completionTime or "").strip() or None,
    )
    db.add(s)
    db.commit()
    return {"ok": True, "id": s.id}


@router.put("/services/{service_id}")
def update_service(service_id: str, body: ServiceIn, admin: User = Depends(require_admin),
                   db: Session = Depends(get_db)):
    _validate(body)
    s = db.get(Service, service_id)
    if not s:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    clash = db.scalar(select(Service).where(Service.slug == body.slug))
    if clash and clash.id != s.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "A service with that slug already exists.")
    s.slug = body.slug
    s.title = body.title
    s.category = body.category
    s.short_desc = body.shortDesc
    s.description = body.description or body.shortDesc
    s.price_mode = body.priceMode
    s.price = body.price
    s.promo_price = body.promoPrice
    s.currency = body.currency
    s.active = body.active
    s.sort_order = body.sortOrder
    s.requirements = [r.strip() for r in body.requirements if r.strip()]
    s.completion_time = (body.completionTime or "").strip() or None
    db.commit()
    return {"ok": True}


@router.post("/services/{service_id}/toggle")
def toggle_service(service_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    s = db.get(Service, service_id)
    if not s:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    s.active = not s.active
    db.commit()
    return {"ok": True, "active": s.active}


# ── Package management ────────────────────────────────────────────────────────

class PackageIn(BaseModel):
    serviceId: str | None = None
    name: str = Field(min_length=2, max_length=120)
    slug: str = Field(min_length=2, max_length=80)
    price: int = Field(ge=0)
    processingTime: str = Field(min_length=1, max_length=80)
    supportLevel: str = Field(min_length=1, max_length=80)
    tagline: str | None = Field(default=None, max_length=200)
    features: list[str] = Field(default_factory=list)
    popular: bool = False
    sortOrder: int = 0


def _package_out(p: Package) -> dict:
    return {
        "id": p.id, "serviceId": p.service_id,
        "serviceTitle": p.service.title if p.service else None,
        "name": p.name, "slug": p.slug, "price": p.price,
        "processingTime": p.processing_time, "supportLevel": p.support_level,
        "tagline": p.tagline, "features": p.features or [], "popular": p.popular,
        "sortOrder": p.sort_order,
    }


def _clean_features(features: list[str]) -> list[str]:
    return [f.strip() for f in features if f and f.strip()][:20]


def _resolve_service_id(db: Session, service_id: str | None) -> str | None:
    if not service_id:
        return None
    if not db.get(Service, service_id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The selected service does not exist.")
    return service_id


@router.get("/packages")
def admin_packages(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Package).order_by(Package.sort_order, Package.name)).all()
    return {"packages": [_package_out(p) for p in rows]}


@router.get("/packages/{package_id}")
def admin_package(package_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    p = db.get(Package, package_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return _package_out(p)


@router.post("/packages", status_code=status.HTTP_201_CREATED)
def create_package(body: PackageIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if db.scalar(select(Package).where(Package.slug == body.slug)):
        raise HTTPException(status.HTTP_409_CONFLICT, "A package with that slug already exists.")
    p = Package(
        id=_mk_id(), service_id=_resolve_service_id(db, body.serviceId),
        name=body.name, slug=body.slug, price=body.price,
        processing_time=body.processingTime, support_level=body.supportLevel,
        tagline=body.tagline, features=_clean_features(body.features),
        popular=body.popular, sort_order=body.sortOrder,
    )
    db.add(p)
    db.commit()
    return {"ok": True, "id": p.id}


@router.put("/packages/{package_id}")
def update_package(package_id: str, body: PackageIn, admin: User = Depends(require_admin),
                   db: Session = Depends(get_db)):
    p = db.get(Package, package_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    clash = db.scalar(select(Package).where(Package.slug == body.slug))
    if clash and clash.id != p.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "A package with that slug already exists.")
    p.service_id = _resolve_service_id(db, body.serviceId)
    p.name = body.name
    p.slug = body.slug
    p.price = body.price
    p.processing_time = body.processingTime
    p.support_level = body.supportLevel
    p.tagline = body.tagline
    p.features = _clean_features(body.features)
    p.popular = body.popular
    p.sort_order = body.sortOrder
    db.commit()
    return {"ok": True}


@router.delete("/packages/{package_id}")
def delete_package(package_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    p = db.get(Package, package_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    db.delete(p)
    db.commit()
    return {"ok": True}


# ── Payment accounts (receiving accounts shown at checkout) ───────────────────

class PaymentAccountIn(BaseModel):
    displayName: str = Field(min_length=2, max_length=120)
    provider: str = Field(min_length=1, max_length=80)
    accountHolder: str | None = Field(default=None, max_length=120)
    accountNumber: str | None = Field(default=None, max_length=60)
    iban: str | None = Field(default=None, max_length=60)
    wallet: str | None = Field(default=None, max_length=60)
    instructions: str | None = Field(default=None, max_length=600)
    checkoutUrl: str | None = Field(default=None, max_length=400)
    currency: str = Field(default="PKR", max_length=8)
    active: bool = True
    priority: int = 0


def _account_out(a: PaymentAccount) -> dict:
    return {
        "id": a.id, "displayName": a.display_name, "provider": a.provider,
        "accountHolder": a.account_holder, "accountNumber": a.account_number,
        "iban": a.iban, "wallet": a.wallet, "instructions": a.instructions,
        "checkoutUrl": a.checkout_url, "currency": a.currency,
        "active": a.active, "priority": a.priority,
    }


def _none_if_blank(v: str | None) -> str | None:
    return v.strip() if v and v.strip() else None


def _apply_account(a: PaymentAccount, body: PaymentAccountIn) -> None:
    a.display_name = body.displayName
    a.provider = body.provider
    a.account_holder = _none_if_blank(body.accountHolder)
    a.account_number = _none_if_blank(body.accountNumber)
    a.iban = _none_if_blank(body.iban)
    a.wallet = _none_if_blank(body.wallet)
    a.instructions = _none_if_blank(body.instructions)
    a.checkout_url = _none_if_blank(body.checkoutUrl)
    a.currency = body.currency
    a.active = body.active
    a.priority = body.priority


@router.get("/payment-accounts")
def admin_payment_accounts(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(PaymentAccount).order_by(PaymentAccount.priority, PaymentAccount.display_name)).all()
    return {"accounts": [_account_out(a) for a in rows]}


@router.get("/payment-accounts/{account_id}")
def admin_payment_account(account_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    a = db.get(PaymentAccount, account_id)
    if not a:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return _account_out(a)


@router.post("/payment-accounts", status_code=status.HTTP_201_CREATED)
def create_payment_account(body: PaymentAccountIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    a = PaymentAccount(id=_mk_id())
    _apply_account(a, body)
    db.add(a)
    db.commit()
    return {"ok": True, "id": a.id}


@router.put("/payment-accounts/{account_id}")
def update_payment_account(account_id: str, body: PaymentAccountIn, admin: User = Depends(require_admin),
                           db: Session = Depends(get_db)):
    a = db.get(PaymentAccount, account_id)
    if not a:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    _apply_account(a, body)
    db.commit()
    return {"ok": True}


@router.post("/payment-accounts/{account_id}/toggle")
def toggle_payment_account(account_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    a = db.get(PaymentAccount, account_id)
    if not a:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    a.active = not a.active
    db.commit()
    return {"ok": True, "active": a.active}


@router.delete("/payment-accounts/{account_id}")
def delete_payment_account(account_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    a = db.get(PaymentAccount, account_id)
    if not a:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    db.delete(a)
    db.commit()
    return {"ok": True}


# ── Tax year & slab management ────────────────────────────────────────────────

class TaxYearCreateIn(BaseModel):
    year: str = Field(min_length=4, max_length=20)
    label: str = Field(min_length=2, max_length=80)


class TaxYearIn(BaseModel):
    label: str = Field(min_length=2, max_length=80)
    published: bool = True
    isDefault: bool = False
    surchargeThreshold: int | None = None
    surchargeRate: float | None = None
    nonSalariedSurchargeThreshold: int | None = None
    nonSalariedSurchargeRate: float | None = None
    companyRate: float | None = None
    smallCompanyRate: float | None = None
    bankingRate: float | None = None
    minTurnoverRate: float | None = None
    # Each slab row: [lower_bound, rate, fixed_tax]. When provided, replaces that
    # category's slabs wholesale.
    salariedSlabs: list[list[float]] | None = None
    nonSalariedSlabs: list[list[float]] | None = None


def _slabs(year: TaxYear, category: str) -> list[list[float]]:
    rows = sorted((s for s in year.slabs if s.category == category),
                  key=lambda s: (s.sort_order, s.lower_bound))
    return [[s.lower_bound, s.rate, s.fixed_tax] for s in rows]


def _year_out(y: TaxYear) -> dict:
    return {
        "id": y.id, "year": y.year, "label": y.label, "published": y.published,
        "isDefault": y.is_default, "active": y.active,
        "surchargeThreshold": y.surcharge_threshold, "surchargeRate": y.surcharge_rate,
        "nonSalariedSurchargeThreshold": y.non_salaried_surcharge_threshold,
        "nonSalariedSurchargeRate": y.non_salaried_surcharge_rate,
        "companyRate": y.company_rate, "smallCompanyRate": y.small_company_rate,
        "bankingRate": y.banking_rate, "minTurnoverRate": y.min_turnover_rate,
        "salariedSlabs": _slabs(y, "SALARIED"),
        "nonSalariedSlabs": _slabs(y, "NON_SALARIED"),
    }


def _replace_slabs(db: Session, year: TaxYear, category: str, rows: list[list[float]]) -> None:
    for s in [s for s in year.slabs if s.category == category]:
        db.delete(s)
    for i, row in enumerate(rows):
        if len(row) < 3:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                "Each slab needs lower bound, rate and fixed tax.")
        lower, rate, fixed = row[0], row[1], row[2]
        if lower < 0 or rate < 0 or rate > 1 or fixed < 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                "Slab values are out of range (rate must be a fraction between 0 and 1).")
        db.add(TaxSlab(tax_year_id=year.id, category=category,
                       lower_bound=int(lower), rate=float(rate), fixed_tax=int(fixed), sort_order=i))


@router.get("/tax-years")
def tax_years(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(TaxYear).order_by(TaxYear.year.desc())).all()
    return {"taxYears": [{
        "id": y.id, "year": y.year, "label": y.label, "published": y.published,
        "isDefault": y.is_default, "slabCount": len(y.slabs),
    } for y in rows]}


@router.get("/tax-years/{year_id}")
def tax_year_detail(year_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    y = db.get(TaxYear, year_id)
    if not y:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return _year_out(y)


@router.post("/tax-years", status_code=status.HTTP_201_CREATED)
def create_tax_year(body: TaxYearCreateIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if db.scalar(select(TaxYear).where(TaxYear.year == body.year)):
        raise HTTPException(status.HTTP_409_CONFLICT, "That tax year already exists.")
    y = TaxYear(id=_mk_id(), year=body.year, label=body.label, active=True, published=False, is_default=False)
    db.add(y)
    db.commit()
    return {"ok": True, "id": y.id}


@router.put("/tax-years/{year_id}")
def update_tax_year(year_id: str, body: TaxYearIn, admin: User = Depends(require_admin),
                    db: Session = Depends(get_db)):
    y = db.get(TaxYear, year_id)
    if not y:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    y.label = body.label
    y.published = body.published
    y.surcharge_threshold = body.surchargeThreshold
    y.surcharge_rate = body.surchargeRate
    y.non_salaried_surcharge_threshold = body.nonSalariedSurchargeThreshold
    y.non_salaried_surcharge_rate = body.nonSalariedSurchargeRate
    y.company_rate = body.companyRate
    y.small_company_rate = body.smallCompanyRate
    y.banking_rate = body.bankingRate
    y.min_turnover_rate = body.minTurnoverRate
    if body.isDefault and not y.is_default:
        for other in db.scalars(select(TaxYear).where(TaxYear.is_default.is_(True))).all():
            other.is_default = False
        y.is_default = True
    elif not body.isDefault:
        y.is_default = False
    if body.salariedSlabs is not None:
        _replace_slabs(db, y, "SALARIED", body.salariedSlabs)
    if body.nonSalariedSlabs is not None:
        _replace_slabs(db, y, "NON_SALARIED", body.nonSalariedSlabs)
    db.commit()
    return {"ok": True}


@router.get("/consultations")
def consultations(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Consultation).order_by(Consultation.created_at.desc())).all()
    return {"consultations": [{
        "id": c.id, "name": c.name, "phone": c.phone, "email": c.email,
        "topic": c.topic, "preferredTime": c.preferred_time, "message": c.message,
        "status": c.status, "createdAt": c.created_at.isoformat(),
    } for c in rows]}


@router.get("/contacts")
def contact_messages(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(ContactMessage).order_by(ContactMessage.created_at.desc())).all()
    return {"contacts": [{
        "id": c.id, "name": c.name, "email": c.email, "subject": c.subject,
        "message": c.message, "createdAt": c.created_at.isoformat(),
    } for c in rows]}


@router.get("/audit-logs")
def audit_logs(limit: int = 100, offset: int = 0,
               admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    total = db.scalar(select(func.count()).select_from(AuditLog)) or 0
    rows = db.scalars(
        select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
    ).all()
    return {"total": int(total), "limit": limit, "offset": offset, "logs": [{
        "id": a.id, "actorEmail": a.actor_email, "action": a.action,
        "entityType": a.entity_type, "entityId": a.entity_id, "detail": a.detail,
        "createdAt": a.created_at.isoformat(),
    } for a in rows]}


@router.get("/payments/{payment_id}/receipt")
def receipt(payment_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    p = db.get(Payment, payment_id)
    if not p or not p.receipt_key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No receipt")
    obj = get_object(p.receipt_key, p.receipt_driver or "local")
    return Response(
        content=obj.body,
        media_type=p.receipt_mime or obj.content_type,
        headers={"Content-Disposition": f'inline; filename="{p.receipt_name or "receipt"}"'},
    )
