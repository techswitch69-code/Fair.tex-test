"""Invoice is issued on payment verification, readable by the owner, and isolated."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker


def _seed(_engine):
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


def _active_account(admin_client):
    admin_client.post("/api/admin/payment-accounts", json={
        "displayName": "Bank", "provider": "Bank", "accountHolder": "FairTax",
        "accountNumber": "1", "active": True,
    })
    return admin_client.get("/api/payment-accounts").json()["accounts"][0]["id"]


def test_invoice_issued_and_owner_can_read(admin_client, register_login, _engine):
    _seed(_engine)
    acct = _active_account(admin_client)
    cust, _ = register_login()
    ref = cust.post("/api/applications", json={"serviceSlug": "ntn-registration"}).json()["reference"]
    # Before payment, there is no invoice.
    assert cust.get(f"/api/applications/{ref}/invoice").status_code == 404
    # Pay + admin verify.
    cust.post(f"/api/applications/{ref}/pay", data={
        "method": "bank_transfer", "reference": "T" + uuid.uuid4().hex[:6], "paymentAccountId": acct})
    assert admin_client.post(f"/api/admin/applications/{ref}/verify-payment").status_code == 200
    # Invoice now exists and is embedded + downloadable.
    detail = cust.get(f"/api/applications/{ref}").json()
    assert detail["invoice"] and detail["invoice"]["paid"] is True
    inv = cust.get(f"/api/applications/{ref}/invoice")
    assert inv.status_code == 200
    assert inv.json()["number"].startswith("INV-")


def test_invoice_is_customer_isolated(admin_client, register_login, _engine):
    _seed(_engine)
    acct = _active_account(admin_client)
    a, _ = register_login()
    ref = a.post("/api/applications", json={"serviceSlug": "ntn-registration"}).json()["reference"]
    a.post(f"/api/applications/{ref}/pay", data={
        "method": "bank_transfer", "reference": "T" + uuid.uuid4().hex[:6], "paymentAccountId": acct})
    admin_client.post(f"/api/admin/applications/{ref}/verify-payment")
    # A different customer cannot read it.
    b, _ = register_login()
    assert b.get(f"/api/applications/{ref}/invoice").status_code == 404
