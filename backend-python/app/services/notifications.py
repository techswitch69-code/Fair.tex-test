"""Outbound delivery of transactional messages (OTP codes, password resets).

Delivery is pluggable and degrades safely:

* Email goes over SMTP when ``SMTP_HOST`` is configured; otherwise the message
  is logged to the server console so local/dev flows still work.
* SMS goes through a configured provider (currently a Twilio REST stub); when no
  provider is configured it falls back to the console, same as email.

Every helper returns a small :class:`DeliveryResult` describing how the message
was handled so callers can decide whether to surface a dev code.
"""
from __future__ import annotations

import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

from ..config import settings

log = logging.getLogger("fairtax.notifications")


@dataclass
class DeliveryResult:
    ok: bool            # the message was handed off without error
    transport: str      # "smtp" | "sms" | "console"
    detail: str = ""    # human-readable note (never the secret itself)


# ── Email ─────────────────────────────────────────────────────────────────────

def send_email(*, to: str, subject: str, text_body: str, html_body: str | None = None) -> DeliveryResult:
    """Send an email via SMTP, or log it when SMTP isn't configured."""
    if not settings.mail_configured:
        log.info("[email:console] to=%s subject=%s\n%s", to, subject, text_body)
        return DeliveryResult(ok=False, transport="console", detail="SMTP not configured; logged to console.")

    msg = EmailMessage()
    msg["From"] = settings.mail_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    host, port, timeout = settings.smtp_host, settings.smtp_port, settings.smtp_timeout
    security = (settings.smtp_security or "starttls").lower()
    try:
        if security == "ssl":
            ctx = ssl.create_default_context()
            with smtplib.SMTP_SSL(host, port, timeout=timeout, context=ctx) as s:
                _smtp_login_send(s, msg)
        else:
            with smtplib.SMTP(host, port, timeout=timeout) as s:
                if security == "starttls":
                    s.starttls(context=ssl.create_default_context())
                _smtp_login_send(s, msg)
        return DeliveryResult(ok=True, transport="smtp", detail=f"Sent to {to}.")
    except Exception as exc:  # pragma: no cover - network failure path
        log.warning("[email:error] to=%s failed: %s", to, exc)
        return DeliveryResult(ok=False, transport="smtp", detail=f"SMTP send failed: {exc}")


def _smtp_login_send(s: smtplib.SMTP, msg: EmailMessage) -> None:
    if settings.smtp_user and settings.smtp_password:
        s.login(settings.smtp_user, settings.smtp_password)
    s.send_message(msg)


# ── SMS ───────────────────────────────────────────────────────────────────────

def send_sms(*, to: str, body: str) -> DeliveryResult:
    """Send an SMS via the configured provider, or log it when none is set."""
    if not settings.sms_configured:
        log.info("[sms:console] to=%s\n%s", to, body)
        return DeliveryResult(ok=False, transport="console", detail="SMS provider not configured; logged to console.")

    provider = (settings.sms_provider or "").lower()
    if provider == "twilio":
        return _send_twilio(to=to, body=body)
    log.warning("[sms:error] unknown SMS_PROVIDER=%s", provider)
    return DeliveryResult(ok=False, transport="sms", detail=f"Unknown SMS provider '{provider}'.")


def _send_twilio(*, to: str, body: str) -> DeliveryResult:  # pragma: no cover - needs network/creds
    import urllib.parse
    import urllib.request

    sid = settings.sms_account_sid
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    data = urllib.parse.urlencode({"To": to, "From": settings.sms_from, "Body": body}).encode()
    auth = f"{sid}:{settings.sms_auth_token}"
    import base64
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Authorization", "Basic " + base64.b64encode(auth.encode()).decode())
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(req, timeout=settings.smtp_timeout) as resp:
            if 200 <= resp.status < 300:
                return DeliveryResult(ok=True, transport="sms", detail=f"Sent to {to}.")
            return DeliveryResult(ok=False, transport="sms", detail=f"Provider returned HTTP {resp.status}.")
    except Exception as exc:
        log.warning("[sms:error] to=%s failed: %s", to, exc)
        return DeliveryResult(ok=False, transport="sms", detail=f"SMS send failed: {exc}")


# ── High-level transactional helpers ──────────────────────────────────────────

def deliver_verification_code(*, channel: str, email: str | None, phone: str | None, code: str,
                              ttl_minutes: int) -> DeliveryResult:
    """Send a one-time verification code over the user's chosen channel."""
    app = settings.app_name
    if channel == "sms":
        if not phone:
            return DeliveryResult(ok=False, transport="console", detail="No phone number on file.")
        return send_sms(to=phone, body=f"{app}: your verification code is {code}. It expires in {ttl_minutes} minutes.")
    # default: email
    if not email:
        return DeliveryResult(ok=False, transport="console", detail="No email on file.")
    subject = f"Your {app} verification code"
    text = (
        f"Your {app} verification code is: {code}\n\n"
        f"This code expires in {ttl_minutes} minutes. If you didn't request it, you can ignore this email."
    )
    html = _code_email_html(app=app, code=code, ttl_minutes=ttl_minutes)
    return send_email(to=email, subject=subject, text_body=text, html_body=html)


def deliver_password_reset(*, email: str, reset_url: str) -> DeliveryResult:
    app = settings.app_name
    subject = f"Reset your {app} password"
    text = (
        f"We received a request to reset your {app} password.\n\n"
        f"Open this link to choose a new password:\n{reset_url}\n\n"
        f"If you didn't request this, you can safely ignore this email."
    )
    html = (
        f"<div style=\"font-family:system-ui,Segoe UI,Arial,sans-serif;color:#141a1d\">"
        f"<p>We received a request to reset your <strong>{app}</strong> password.</p>"
        f"<p><a href=\"{reset_url}\" style=\"background:#15b3ca;color:#fff;padding:10px 18px;"
        f"border-radius:8px;text-decoration:none;font-weight:600\">Reset password</a></p>"
        f"<p style=\"color:#5b6b73;font-size:13px\">If you didn't request this, you can ignore this email.</p>"
        f"</div>"
    )
    return send_email(to=email, subject=subject, text_body=text, html_body=html)


def _code_email_html(*, app: str, code: str, ttl_minutes: int) -> str:
    return (
        f"<div style=\"font-family:system-ui,Segoe UI,Arial,sans-serif;color:#141a1d\">"
        f"<p>Your <strong>{app}</strong> verification code is:</p>"
        f"<p style=\"font-size:28px;font-weight:800;letter-spacing:4px;color:#0b7c8c\">{code}</p>"
        f"<p style=\"color:#5b6b73;font-size:13px\">This code expires in {ttl_minutes} minutes. "
        f"If you didn't request it, you can ignore this email.</p>"
        f"</div>"
    )
