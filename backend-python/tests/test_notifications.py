"""Tests for transactional delivery (OTP / password reset).

These are pure-logic tests: no real network. The SMTP path is exercised by
capturing the message smtplib would send via a fake client.
"""
from __future__ import annotations

import app.services.notifications as notif
from app.config import settings


def test_console_fallback_when_smtp_not_configured(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", None, raising=False)
    r = notif.deliver_verification_code(
        channel="email", email="user@example.com", phone=None, code="123456", ttl_minutes=10
    )
    assert r.ok is False
    assert r.transport == "console"


def test_sms_requires_phone(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", None, raising=False)
    r = notif.deliver_verification_code(
        channel="sms", email=None, phone=None, code="123456", ttl_minutes=10
    )
    assert r.ok is False
    assert "phone" in r.detail.lower()


class _FakeSMTP:
    """Minimal stand-in for smtplib.SMTP capturing the sent message."""
    sent: list = []

    def __init__(self, host, port, timeout=0):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        self.user = user

    def send_message(self, msg):
        _FakeSMTP.sent.append(msg)


def test_smtp_path_sends_message(monkeypatch):
    _FakeSMTP.sent.clear()
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com", raising=False)
    monkeypatch.setattr(settings, "smtp_port", 587, raising=False)
    monkeypatch.setattr(settings, "smtp_security", "starttls", raising=False)
    monkeypatch.setattr(settings, "smtp_user", None, raising=False)
    monkeypatch.setattr(settings, "smtp_password", None, raising=False)
    monkeypatch.setattr(notif.smtplib, "SMTP", _FakeSMTP)

    r = notif.deliver_verification_code(
        channel="email", email="user@example.com", phone=None, code="654321", ttl_minutes=10
    )
    assert r.ok is True
    assert r.transport == "smtp"
    assert len(_FakeSMTP.sent) == 1
    msg = _FakeSMTP.sent[0]
    assert msg["To"] == "user@example.com"
    # the code is present in the plain-text body
    body = msg.get_body(preferencelist=("plain",)).get_content()
    assert "654321" in body
