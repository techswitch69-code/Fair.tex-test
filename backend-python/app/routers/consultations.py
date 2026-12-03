"""Public consultation booking — writes to the consultations table.

Anyone can request a callback/consultation (no login required). Rate-limited to
curb spam. Mirrors Befiler's consultation form at a functional level.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Consultation
from ..ratelimit import ip_of, normalize_phone, rate_limit

router = APIRouter(prefix="/api/consultations", tags=["consultations"])


class ConsultationIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=6, max_length=40)
    email: str | None = Field(default=None, max_length=254)
    topic: str | None = Field(default=None, max_length=120)
    preferredTime: str | None = Field(default=None, max_length=60)
    message: str | None = Field(default=None, max_length=2000)


@router.post("", status_code=status.HTTP_201_CREATED)
def book(body: ConsultationIn, request: Request, db: Session = Depends(get_db)):
    rl = rate_limit(f"consult:{ip_of(request.headers)}", 8, 60 * 60 * 1000, category="general")
    if not rl.ok:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Please try again later.")

    phone = normalize_phone(body.phone) or body.phone.strip()
    row = Consultation(
        name=body.name.strip(),
        phone=phone,
        email=(body.email.strip().lower() if body.email else None),
        topic=(body.topic.strip() if body.topic else None),
        preferred_time=(body.preferredTime.strip() if body.preferredTime else None),
        message=(body.message.strip() if body.message else None),
        status="NEW",
    )
    db.add(row)
    db.commit()
    return {"ok": True}
