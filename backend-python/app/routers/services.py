"""Public catalogue: active services and their packages, with resolved pricing."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..domain.pricing import ServicePricing, resolve_price
from ..models import Package, Service

router = APIRouter(prefix="/api/services", tags=["services"])


def _price_payload(s: Service) -> dict:
    r = resolve_price(ServicePricing(
        price_mode=s.price_mode, price=s.price, promo_price=s.promo_price,
        promo_ends=s.promo_ends, currency=s.currency, pricing_active=s.pricing_active,
        price_from=s.price_from,
    ))
    return {"mode": r.mode, "amount": r.amount, "label": r.label,
            "promoActive": r.promo_active, "wasAmount": r.was_amount, "currency": r.currency}


def _package_payload(p: Package) -> dict:
    return {
        "id": p.id, "name": p.name, "slug": p.slug, "price": p.price,
        "processingTime": p.processing_time, "supportLevel": p.support_level,
        "tagline": p.tagline, "features": p.features, "popular": p.popular,
    }


def _packages_for(db: Session, service_id: str) -> list[dict]:
    rows = db.scalars(
        select(Package).where(Package.service_id == service_id).order_by(Package.sort_order)
    ).all()
    return [_package_payload(p) for p in rows]


def _service_out(s: Service, db: Session) -> dict:
    return {
        "id": s.id, "slug": s.slug, "title": s.title, "category": s.category,
        "icon": s.icon, "shortDesc": s.short_desc, "description": s.description,
        "features": s.features, "requirements": s.requirements,
        "completionTime": s.completion_time, "processSteps": s.process_steps,
        "price": _price_payload(s), "active": s.active, "sortOrder": s.sort_order,
        "packages": _packages_for(db, s.id),
    }


@router.get("")
def list_services(db: Session = Depends(get_db)):
    rows = db.scalars(select(Service).where(Service.active.is_(True)).order_by(Service.sort_order)).all()
    return {"services": [_service_out(s, db) for s in rows]}


@router.get("/{slug}")
def get_service(slug: str, db: Session = Depends(get_db)):
    s = db.scalar(select(Service).where(Service.slug == slug))
    if not s or not s.active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Service not found")
    return _service_out(s, db)
