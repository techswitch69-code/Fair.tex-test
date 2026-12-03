"""Integration regression tests for the security-critical bug fixes.

Covered:
  * BUG 1  — inactive services must reject new applications
  * BUG 9  — customer documents must not be accessible cross-customer
  * BUG 10 — a submitted receipt stays PENDING (never auto-PAID); no duplicates
  * BUG 12 — ownership + role enforcement (cross-customer and admin endpoints)

Skipped automatically when no PostgreSQL test DB is configured (see conftest).
"""
from __future__ import annotations

import uuid


def _mk_service(admin_client, *, active=True, price=0, mode="free"):
    slug = "svc-" + uuid.uuid4().hex[:8]
    r = admin_client.post("/api/admin/services", json={
        "slug": slug, "title": "Test Service", "shortDesc": "a test service",
        "priceMode": mode, "price": price, "active": active,
    })
    assert r.status_code in (200, 201), r.text
    return slug


# ── BUG 1 ─────────────────────────────────────────────────────────────────────

def test_bug1_inactive_service_rejects_application(register_login, admin_client):
    cust, _ = register_login()
    active = _mk_service(admin_client, active=True)
    inactive = _mk_service(admin_client, active=False)

    # Active service accepts.
    r = cust.post("/api/applications", json={"serviceSlug": active})
    assert r.status_code == 201, r.text

    # Inactive service is rejected even though the client posts the slug directly.
    r = cust.post("/api/applications", json={"serviceSlug": inactive})
    assert r.status_code == 400, r.text

    # Unknown service -> 404.
    r = cust.post("/api/applications", json={"serviceSlug": "does-not-exist"})
    assert r.status_code == 404, r.text


# ── BUG 12 ────────────────────────────────────────────────────────────────────

def test_bug12_cross_customer_and_admin_guard(register_login, admin_client):
    a, _ = register_login()
    b, _ = register_login()
    slug = _mk_service(admin_client, active=True)
    ref = a.post("/api/applications", json={"serviceSlug": slug}).json()["reference"]

    # Owner can read; another customer cannot (404, not 403, to avoid leaking existence).
    assert a.get(f"/api/applications/{ref}").status_code == 200
    assert b.get(f"/api/applications/{ref}").status_code == 404

    # A customer cannot reach an admin-only endpoint.
    assert a.get("/api/admin/applications").status_code == 403


# ── BUG 9 ─────────────────────────────────────────────────────────────────────

def test_bug9_documents_isolated_between_customers(register_login, admin_client):
    a, _ = register_login()
    b, _ = register_login()
    slug = _mk_service(admin_client, active=True)
    ref = a.post("/api/applications", json={"serviceSlug": slug}).json()["reference"]

    pdf = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
    r = a.post(f"/api/applications/{ref}/documents",
               files={"file": ("return.pdf", pdf, "application/pdf")})
    assert r.status_code == 201, r.text

    doc_id = a.get(f"/api/applications/{ref}/documents").json()["documents"][0]["id"]

    # Owner can download; the other customer cannot list or download.
    assert a.get(f"/api/applications/{ref}/documents/{doc_id}").status_code == 200
    assert b.get(f"/api/applications/{ref}/documents").status_code == 404
    assert b.get(f"/api/applications/{ref}/documents/{doc_id}").status_code == 404


# ── BUG 10 ────────────────────────────────────────────────────────────────────

def test_bug10_receipt_submission_stays_pending(register_login, admin_client):
    cust, _ = register_login()
    slug = _mk_service(admin_client, active=True, price=5000, mode="fixed")
    acct_id = admin_client.post("/api/admin/payment-accounts", json={
        "displayName": "Bank Alfalah", "provider": "Bank Alfalah", "active": True,
    }).json()["id"]

    ref = cust.post("/api/applications", json={"serviceSlug": slug}).json()["reference"]

    # Submitting a bank-transfer claim must NOT mark the application paid.
    r = cust.post(f"/api/applications/{ref}/pay",
                  data={"method": "bank_transfer", "paymentAccountId": acct_id, "reference": "TXN-1"})
    assert r.status_code in (200, 201), r.text

    detail = cust.get(f"/api/applications/{ref}").json()
    assert detail["status"] == "PAYMENT_PENDING"
    assert detail["status"] != "PAID"

    # A second submission while one is pending is de-duplicated: it is reported
    # as already pending and does NOT create a second payment or mark it paid.
    r2 = cust.post(f"/api/applications/{ref}/pay",
                   data={"method": "bank_transfer", "paymentAccountId": acct_id})
    assert r2.status_code == 200, r2.text
    assert r2.json().get("alreadyPending") is True
    assert cust.get(f"/api/applications/{ref}").json()["status"] == "PAYMENT_PENDING"
