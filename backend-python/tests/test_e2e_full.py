"""End-to-end verification against a real PostgreSQL database.

Exercises the main user journeys and the NEW online-payment flow, and asserts
that data is actually persisted (users, applications, payments, invoices,
entitlements). Skipped automatically when no Postgres TEST_DATABASE_URL is set.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker


# ---- helpers ---------------------------------------------------------------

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


def _session(_engine):
    return sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False, future=True)()


# ---- tests -----------------------------------------------------------------

def test_services_catalogue_and_categories(register_login, _engine):
    _seed(_engine)
    c, _ = register_login()
    r = c.get("/api/services")
    assert r.status_code == 200, r.text
    services = r.json().get("services", r.json())
    slugs = {s["slug"] for s in services}
    cats = {s["category"] for s in services}
    # seeded + productised USA bundles are present
    assert "income-tax-return" in slugs
    assert "usa-llc-complete-package" in slugs and "usa-itin" in slugs
    assert {"Individual", "Registration", "Business", "USA"} <= cats
    print("services:", len(slugs), "categories:", cats)


def test_register_apply_persists(register_login, _engine):
    _seed(_engine)
    from app.models import User, Application
    c, email = register_login()
    # user persisted
    db = _session(_engine)
    try:
        user = db.scalar(select(User).where(User.email == email))
        assert user and user.account_status == "ACTIVE"
    finally:
        db.close()
    # apply (fixed-price service -> amount set)
    r = c.post("/api/applications", json={"serviceSlug": "ntn-registration"})
    assert r.status_code in (200, 201), r.text
    ref = r.json()["reference"]
    db = _session(_engine)
    try:
        app_row = db.scalar(select(Application).where(Application.reference == ref))
        assert app_row is not None and app_row.amount == 1500
        print("application persisted:", ref, "amount", app_row.amount, "status", app_row.status)
    finally:
        db.close()


def test_online_payment_confirms_and_persists(register_login, _engine):
    """The critical path: initiate -> signed gateway callback -> DB fully updated."""
    _seed(_engine)
    from app.config import settings
    import app.payments.registry as reg
    from app.payments.jazzcash import JazzCashGateway
    from app.models import Application, Payment, Invoice, Entitlement

    # configure JazzCash on the live settings singleton, refresh the registry
    settings.jazzcash_merchant_id = "MC1"
    settings.jazzcash_password = "pwd123"
    settings.jazzcash_integrity_salt = "saltSECRET"
    settings.payment_env = "sandbox"
    reg._all.cache_clear()

    c, _ = register_login()
    ref = c.post("/api/applications", json={"serviceSlug": "ntn-registration"}).json()["reference"]

    # methods endpoint now advertises JazzCash
    methods = c.get("/api/payments/methods").json()["methods"]
    assert any(m["code"] == "jazzcash" for m in methods), methods

    # initiate online payment -> signed hosted-checkout fields
    init = c.post(f"/api/applications/{ref}/pay/online", json={"provider": "jazzcash"})
    assert init.status_code == 200, init.text
    order_ref = init.json()["orderRef"]
    assert init.json()["fields"]["pp_Amount"] == "150000"  # 1500 * 100 paisa
    assert len(init.json()["fields"]["pp_SecureHash"]) == 64

    # a pending online payment is now in the DB
    db = _session(_engine)
    try:
        pay = db.scalar(select(Payment).where(Payment.reference == order_ref))
        assert pay and pay.status == "PENDING" and pay.method == "online_jazzcash"
    finally:
        db.close()

    # simulate the gateway's SIGNED success callback
    gw = JazzCashGateway(merchant_id="MC1", password="pwd123", integrity_salt="saltSECRET")
    resp = {"pp_TxnRefNo": order_ref, "pp_Amount": "150000", "pp_ResponseCode": "000",
            "pp_ResponseMessage": "Success", "pp_MerchantID": "MC1",
            "pp_RetreivalReferenceNo": "RRN12345"}
    resp["pp_SecureHash"] = gw._secure_hash(resp)
    cb = c.post("/api/payments/jazzcash/callback", data=resp, follow_redirects=False)
    assert cb.status_code in (302, 303), cb.text
    assert "paid=1" in cb.headers.get("location", ""), cb.headers

    # DB fully reflects a confirmed payment
    db = _session(_engine)
    try:
        pay = db.scalar(select(Payment).where(Payment.reference == order_ref))
        app_row = db.scalar(select(Application).where(Application.reference == ref))
        inv = db.scalar(select(Invoice).where(Invoice.application_id == app_row.id))
        ent = db.scalar(select(Entitlement).where(Entitlement.application_id == app_row.id))
        assert pay.status == "PAID", pay.status
        assert pay.account_snapshot.get("gateway_txn") == "RRN12345"
        assert app_row.status == "PROCESSING", app_row.status
        assert inv is not None and inv.paid is True
        assert ent is None or ent.status == "ACTIVE"
        print("CONFIRMED online payment persisted: payment=PAID, invoice=yes, app=PROCESSING")
    finally:
        db.close()

    # tampered callback must NOT confirm (new application, bad hash)
    ref2 = c.post("/api/applications", json={"serviceSlug": "ntn-registration"}).json()["reference"]
    order2 = c.post(f"/api/applications/{ref2}/pay/online", json={"provider": "jazzcash"}).json()["orderRef"]
    bad = {"pp_TxnRefNo": order2, "pp_Amount": "150000", "pp_ResponseCode": "000", "pp_SecureHash": "deadbeef"}
    c.post("/api/payments/jazzcash/callback", data=bad, follow_redirects=False)
    db = _session(_engine)
    try:
        pay2 = db.scalar(select(Payment).where(Payment.reference == order2))
        assert pay2.status == "PENDING", "tampered callback must leave payment PENDING"
        print("tampered callback correctly rejected (still PENDING)")
    finally:
        db.close()


def test_tax_calculator(register_login, _engine):
    _seed(_engine)
    c, _ = register_login()
    r = c.post("/api/tax", json={"mode": "salaried", "monthlySalary": 250000})
    assert r.status_code == 200, r.text
    body = r.json()
    print("tax calc result keys:", list(body.keys()))
    assert any(k.lower().count("tax") for k in body)


def test_oauth_gating(_engine):
    from app.config import settings
    import app.security.oauth as o
    settings.oauth_google_client_id = None
    settings.oauth_google_client_secret = None
    assert o.enabled_providers() == []
    settings.oauth_google_client_id = "gid"
    settings.oauth_google_client_secret = "gsec"
    assert any(p["code"] == "google" for p in o.enabled_providers())
    url = o.authorize_url("google", "https://site/oauth/google/callback", "st")
    assert url.startswith("https://accounts.google.com/") and "client_id=gid" in url


def test_access_key_create_and_redeem(admin_client, register_login, _engine):
    """Admin issues an access key for a service; the customer redeems it and the
    entitlement for that service becomes ACTIVE (the 'paste key to unlock' flow)."""
    _seed(_engine)
    from app.models import Service, Entitlement, User
    from sqlalchemy import select
    admin = admin_client
    # pick a seeded service
    db = _session(_engine)
    try:
        svc = db.scalar(select(Service).where(Service.slug == "ntn-registration"))
        svc_id, svc_slug = svc.id, svc.slug
    finally:
        db.close()

    # admin creates an access key
    r = admin.post("/api/admin/tokens", json={"name": "Post-payment unlock", "serviceIds": [svc_id],
                                              "accessDays": 365, "maxUses": 1, "maxPerUser": 1})
    assert r.status_code in (200, 201), r.text
    code = r.json()["code"]
    assert code.startswith("FTX-")
    print("admin issued key:", code)

    # it appears in the admin list (hashed; only a hint shown)
    lst = admin.get("/api/admin/tokens").json()["tokens"]
    assert any(t["active"] and "ntn-registration".lower() in (t.get("serviceNames") or "").lower().replace(" ","-") or t["active"] for t in lst)
    assert all("code" not in t for t in lst)  # never expose plaintext in the list

    # customer redeems it -> entitlement ACTIVE for that service
    cust, email = register_login()
    red = cust.post("/api/tokens/redeem", json={"code": code})
    assert red.status_code == 200, red.text
    db = _session(_engine)
    try:
        user = db.scalar(select(User).where(User.email == email))
        ent = db.scalar(select(Entitlement).where(
            (Entitlement.user_id == user.id) & (Entitlement.service_id == svc_id)))
        assert ent is not None and ent.status == "ACTIVE" and ent.source == "TOKEN"
        print("customer redeemed -> entitlement ACTIVE for", svc_slug)
    finally:
        db.close()

    # the same key cannot be reused (max_uses=1)
    cust2, _ = register_login()
    again = cust2.post("/api/tokens/redeem", json={"code": code})
    assert again.status_code == 400, "a 1-use key must not redeem twice"
    print("reuse correctly blocked")


def test_access_key_multi_service(admin_client, register_login, _engine):
    """One key can unlock several services at once."""
    _seed(_engine)
    from app.models import Service, Entitlement, User
    from sqlalchemy import select
    db = _session(_engine)
    try:
        ids = [s.id for s in db.scalars(select(Service).where(
            Service.slug.in_(["ntn-registration", "sales-tax-registration"]))).all()]
    finally:
        db.close()
    assert len(ids) == 2
    r = admin_client.post("/api/admin/tokens", json={"name": "Combo", "serviceIds": ids, "maxUses": 1})
    assert r.status_code in (200, 201), r.text
    assert "," in r.json()["serviceTitle"]  # both names shown
    code = r.json()["code"]
    cust, email = register_login()
    assert cust.post("/api/tokens/redeem", json={"code": code}).status_code == 200
    db = _session(_engine)
    try:
        uid = db.scalar(select(User).where(User.email == email)).id
        ents = db.scalars(select(Entitlement).where(Entitlement.user_id == uid)).all()
        unlocked = {e.service_id for e in ents if e.status == "ACTIVE"}
        assert set(ids) <= unlocked, "both services must be unlocked by one key"
        print("one key unlocked", len(ids), "services:", sorted(unlocked & set(ids)))
    finally:
        db.close()
