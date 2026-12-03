"""Public contact form — writes to the contact_messages table.

Anyone can send a message from the public "Contact us" page (no login required).
Rate-limited to curb spam. Every new message also raises an in-app notification
for each ADMIN so the team sees it in their notification feed, and is emailed to
the configured mailbox when SMTP is set up. Mirrors Befiler's contact form at a
functional level.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import ContactMessage, Notification, User
from ..ratelimit import ip_of, rate_limit
from ..schemas import EmailStr
from ..services.notifications import send_email

log = logging.getLogger("contacts")
router = APIRouter(prefix="/api/contacts", tags=["contacts"])


class ContactIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    subject: str | None = Field(default=None, max_length=160)
    message: str = Field(min_length=5, max_length=4000)


@router.post("", status_code=status.HTTP_201_CREATED)
def submit(body: ContactIn, request: Request, db: Session = Depends(get_db)):
    rl = rate_limit(f"contact:{ip_of(request.headers)}", 8, 60 * 60 * 1000, category="general")
    if not rl.ok:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many messages. Please try again later.")

    name = body.name.strip()
    email = body.email.strip().lower()
    subject = (body.subject.strip() if body.subject else None) or "Website contact message"
    message = body.message.strip()

    row = ContactMessage(name=name, email=email, subject=subject, message=message)
    db.add(row)

    # Surface the message to every admin via the in-app notification feed.
    admin_ids = db.scalars(select(User.id).where(User.role == "ADMIN")).all()
    preview = message if len(message) <= 200 else message[:197] + "…"
    for admin_id in admin_ids:
        db.add(Notification(
            user_id=admin_id,
            title=f"New contact message from {name}",
            body=f"{subject}\n{preview}",
        ))
    db.commit()

    # Best-effort email to the dedicated contact mailbox (CONTACT_EMAIL_TO, or
    # the SMTP from-address) — never the visitor's own address, and never block
    # the user on delivery. We log the true delivery outcome and never claim a
    # message was emailed when it was not.
    delivered = False
    try:
        result = send_email(
            to=settings.contact_recipient,
            subject=f"[Contact] {subject}",
            text_body=f"Reply-To: {name} <{email}>\n\n{message}",
        )
        delivered = bool(result.ok)
        if not result.ok:
            log.info("contact email not delivered (saved to DB): transport=%s detail=%s",
                     result.transport, result.detail)
    except Exception as err:  # noqa: BLE001
        log.warning("contact email send raised (message still saved to DB): %s", err)

    # The message is always persisted; `emailed` reflects the real outcome.
    return {"ok": True, "emailed": delivered}
