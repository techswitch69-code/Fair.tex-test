"""DB-backed rate limiter (the free, no-Redis alternative): enforcement, window
reset, shared counter, and fail-closed on error in production."""
from __future__ import annotations

import time

import pytest
from sqlalchemy.orm import sessionmaker

import app.database as appdb
from app import ratelimit as R
from app.config import settings


@pytest.fixture()
def db_backend(_engine):
    """Point the limiter's SessionLocal at the test DB and select the db backend."""
    node_env, store, redis_url = settings.node_env, settings.rate_limit_store, settings.redis_url
    orig_sessionlocal = appdb.SessionLocal
    appdb.SessionLocal = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False, future=True)
    settings.rate_limit_store = "db"
    settings.redis_url = None
    R._reset_store()
    # clean table
    s = appdb.SessionLocal()
    try:
        from sqlalchemy import text
        s.execute(text("DELETE FROM rate_limits"))
        s.commit()
    finally:
        s.close()
    yield
    settings.node_env, settings.rate_limit_store, settings.redis_url = node_env, store, redis_url
    appdb.SessionLocal = orig_sessionlocal
    R._reset_store()


def test_backend_selects_db_without_redis(db_backend):
    assert settings.rate_limit_backend == "db"
    assert R.rate_limit_health()["backend"] == "db"


def test_db_enforces_limit(db_backend):
    results = [R.rate_limit("login:db-enforce", 3, 10_000).ok for _ in range(5)]
    assert results == [True, True, True, False, False]


def test_db_window_resets_after_expiry(db_backend):
    # limit 2 in a 1-second window; after it elapses the counter resets.
    assert R.rate_limit("login:db-window", 2, 1_000).ok is True
    assert R.rate_limit("login:db-window", 2, 1_000).ok is True
    assert R.rate_limit("login:db-window", 2, 1_000).ok is False
    time.sleep(1.2)
    assert R.rate_limit("login:db-window", 2, 1_000).ok is True


def test_db_counter_is_shared_not_per_process(db_backend):
    # Two separate calls hit the SAME row in the DB (shared store), unlike the
    # per-process dict — the count persists in `rate_limits`.
    from sqlalchemy import text
    R.rate_limit("login:db-shared", 5, 10_000)
    R.rate_limit("login:db-shared", 5, 10_000)
    s = appdb.SessionLocal()
    try:
        count = s.execute(text("SELECT count FROM rate_limits WHERE key='login:db-shared'")).scalar()
    finally:
        s.close()
    assert count == 2


def test_db_error_fails_closed_for_protected_in_production(db_backend, monkeypatch):
    settings.node_env = "production"

    class _Boom:
        def __call__(self):
            raise RuntimeError("db down")
    monkeypatch.setattr(appdb, "SessionLocal", _Boom())
    # Security-sensitive op must FAIL CLOSED (not silently use in-process).
    assert R.rate_limit("login:db-fail", 5, 10_000).ok is False


def test_db_error_degrades_gracefully_in_dev(db_backend, monkeypatch):
    settings.node_env = "development"

    class _Boom:
        def __call__(self):
            raise RuntimeError("db down")
    monkeypatch.setattr(appdb, "SessionLocal", _Boom())
    assert R.rate_limit("login:db-fail-dev", 5, 10_000).ok is True
