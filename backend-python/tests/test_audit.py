"""Audit trail: admin money/trust actions are recorded and visible to admins."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker


def _seed(_engine):
    """Seed services + a published tax year directly into the test DB (once)."""
    from app.models import Service
    from scripts.seed import seed_services, seed_tax_year
    S = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False, future=True)
    db = S()
    try:
        if not db.scalar(select(Service).limit(1)):
            seed_tax_year(db)
            seed_services(db)
            db.commit()
    finally:
        db.close()


def _register_and_apply(register_login):
    c, _ = register_login()
    # Apply for a paid service.
    r = c.post("/api/applications", json={"serviceSlug": "ntn-registration"})
    assert r.status_code in (200, 201), r.text
    ref = r.json()["reference"]
    return c, ref


def _pay(c, ref):
    accounts = c.get("/api/payment-accounts").json()["accounts"]
    assert accounts, "a seeded/active payment account is required"
    r = c.post(f"/api/applications/{ref}/pay", data={
        "method": "bank_transfer", "reference": "TXN-" + uuid.uuid4().hex[:8],
        "paymentAccountId": accounts[0]["id"],
    })
    assert r.status_code == 200, r.text


def test_verify_payment_is_audited(admin_client, register_login, _engine, client):
    _seed(_engine)
    # Seed an active payment account via the admin API.
    admin_client.post("/api/admin/payment-accounts", json={
        "displayName": "Test Bank", "provider": "Bank", "accountHolder": "FairTax",
        "accountNumber": "123", "active": True,
    })
    c, ref = _register_and_apply(register_login)
    _pay(c, ref)

    v = admin_client.post(f"/api/admin/applications/{ref}/verify-payment")
    assert v.status_code == 200, v.text

    logs = admin_client.get("/api/admin/audit-logs").json()["logs"]
    assert any(l["action"] == "payment.verify" and l["entityId"] for l in logs), logs
    # The actor email is captured.
    verify_row = next(l for l in logs if l["action"] == "payment.verify")
    assert verify_row["actorEmail"] and "@" in verify_row["actorEmail"]


def test_token_create_and_revoke_are_audited(admin_client, _engine):
    _seed(_engine)
    service_id = admin_client.get("/api/admin/services").json()["services"][0]["id"]
    created = admin_client.post("/api/admin/tokens", json={
        "name": "Audit test key", "serviceIds": [service_id], "maxUses": 1,
    })
    assert created.status_code in (200, 201), created.text
    token_id = created.json()["id"]

    rev = admin_client.post(f"/api/admin/tokens/{token_id}/revoke")
    assert rev.status_code == 200, rev.text

    logs = admin_client.get("/api/admin/audit-logs").json()["logs"]
    actions = {l["action"] for l in logs}
    assert "token.create" in actions and "token.revoke" in actions, actions


def test_audit_logs_require_admin(client, _engine):
    r = client.get("/api/admin/audit-logs")
    assert r.status_code in (401, 403), r.text
