"""Integration-test fixtures.

These exercise the real FastAPI app against a PostgreSQL test database. They are
skipped automatically when no Postgres test DB is configured, so the pure-unit
suite still runs anywhere. To run them, point TEST_DATABASE_URL (or DATABASE_URL)
at a disposable Postgres database:

    TEST_DATABASE_URL=postgresql+psycopg://user@/fairtax_test?host=/tmp&port=5432 pytest
"""
from __future__ import annotations

import os
import uuid

import pytest

TEST_DB = os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL")
_HAS_PG = bool(TEST_DB) and TEST_DB.startswith("postgresql")

# Ensure a signing secret exists before the app imports settings.
os.environ.setdefault("AUTH_SECRET", "test-secret-test-secret-test-secret-123456")
os.environ.setdefault("NODE_ENV", "development")


@pytest.fixture(scope="session")
def _engine():
    if not _HAS_PG:
        pytest.skip("No PostgreSQL TEST_DATABASE_URL configured")
    from sqlalchemy import create_engine
    from app.database import Base
    import app.models  # noqa: F401 — register all mappers
    engine = create_engine(TEST_DB, future=True)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def client(_engine):
    """A TestClient whose DB sessions hit the test engine."""
    from sqlalchemy.orm import sessionmaker
    from fastapi.testclient import TestClient
    from app.main import app
    from app.database import get_db

    TestingSession = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False, future=True)

    def _override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _new_client(_engine):
    """A fresh TestClient with its own cookie jar (for a second customer)."""
    from sqlalchemy.orm import sessionmaker
    from fastapi.testclient import TestClient
    from app.main import app
    from app.database import get_db

    TestingSession = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False, future=True)

    def _override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app)


@pytest.fixture()
def register_login(_engine):
    """Factory: returns a logged-in TestClient for a brand-new customer."""
    def _make():
        c = _new_client(_engine)
        email = f"user_{uuid.uuid4().hex[:10]}@example.com"
        r = c.post("/api/auth/register", json={"email": email, "password": "TestPass123", "fullName": "T U"})
        assert r.status_code in (200, 201), r.text
        return c, email
    return _make


@pytest.fixture()
def admin_client(_engine):
    """A logged-in ADMIN client (seeded directly into the test DB)."""
    from sqlalchemy.orm import sessionmaker
    from app.models import User
    from app.security.passwords import hash_password

    email = f"admin_{uuid.uuid4().hex[:8]}@example.com"
    S = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False, future=True)
    db = S()
    try:
        from app.ids import create_id
        db.add(User(id=create_id(), full_name="Admin", email=email,
                    password_hash=hash_password("AdminPass123"), role="ADMIN",
                    account_status="ACTIVE", email_verified=True))
        db.commit()
    finally:
        db.close()

    c = _new_client(_engine)
    r = c.post("/api/auth/login", json={"email": email, "password": "AdminPass123"})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    """Isolate tests from each other's rate-limit budget (in-process store,
    1-hour window). Without this, the cumulative registrations across the whole
    session can trip the per-IP limit and fail unrelated tests."""
    try:
        from app import ratelimit as _rl
        _rl._protected.clear()
        _rl._general.clear()
    except Exception:
        pass
    yield
