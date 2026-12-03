"""Public contact form: validation, persistence, and admin visibility."""
from __future__ import annotations


def test_contact_message_persists_and_is_listed(client, admin_client, _engine):
    # Public submission succeeds.
    r = client.post("/api/contacts", json={
        "name": "Ayesha Khan",
        "email": "ayesha@example.com",
        "subject": "Need help filing",
        "message": "I want to file my 2025 return, please call me.",
    })
    assert r.status_code == 201, r.text

    # It is persisted and visible to an admin.
    lst = admin_client.get("/api/admin/contacts")
    assert lst.status_code == 200, lst.text
    rows = lst.json()["contacts"]
    assert any(c["email"] == "ayesha@example.com" and c["name"] == "Ayesha Khan" for c in rows)

    # It is reflected in the overview counter.
    ov = admin_client.get("/api/admin/overview")
    assert ov.status_code == 200, ov.text
    assert ov.json().get("contactMessages", 0) >= 1


def test_contact_validation_rejects_bad_input(client, _engine):
    # Too-short message and invalid email are rejected (422), nothing saved.
    r = client.post("/api/contacts", json={"name": "X", "email": "not-an-email", "message": "hi"})
    assert r.status_code == 422, r.text


def test_contact_requires_no_login(client, _engine):
    # No auth cookie needed — a public visitor can reach the endpoint.
    r = client.post("/api/contacts", json={
        "name": "Walk In", "email": "walkin@example.com",
        "message": "Just a general enquiry about your services.",
    })
    assert r.status_code == 201, r.text


def test_admin_contacts_requires_admin(client, _engine):
    # A non-admin (unauthenticated) caller cannot read the contact inbox.
    r = client.get("/api/admin/contacts")
    assert r.status_code in (401, 403), r.text
