"""Redis-backed rate limiting: connectivity, enforcement, and failure policy.

Live-Redis tests use REDIS_TEST_URL (CI provides a redis service; locally point
it at a running redis-server) and skip if it isn't reachable. The failure-policy
tests use a dead port and need no server, so they always run.
"""
from __future__ import annotations

import os

import pytest

from app import ratelimit as R
from app.config import settings

DEAD_URL = "redis://127.0.0.1:1/0"  # guaranteed-refused port


@pytest.fixture()
def restore_settings():
    """Save/restore the settings the tests mutate, and clear the redis cache."""
    node_env, redis_url = settings.node_env, settings.redis_url
    R._reset_redis_cache()
    yield
    settings.node_env, settings.redis_url = node_env, redis_url
    R._reset_redis_cache()
    R._reset_store()


def _live_redis_url() -> str | None:
    url = os.environ.get("REDIS_TEST_URL")
    if not url:
        return None
    try:
        import redis
        redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1).ping()
        return url
    except Exception:
        return None


# ── Connectivity + enforcement against a real Redis ───────────────────────────

def test_redis_connectivity_and_health(restore_settings):
    url = _live_redis_url()
    if not url:
        pytest.skip("no reachable REDIS_TEST_URL")
    settings.node_env, settings.redis_url = "development", url
    R._reset_redis_cache()
    h = R.redis_health()
    assert h["configured"] is True and h["reachable"] is True


def test_rate_limit_enforced_via_redis(restore_settings):
    url = _live_redis_url()
    if not url:
        pytest.skip("no reachable REDIS_TEST_URL")
    settings.node_env, settings.redis_url = "development", url
    R._reset_redis_cache()
    import redis
    c = redis.Redis.from_url(url, decode_responses=True)
    key = "login:test-enforce"
    c.delete(f"rl:{key}")
    results = [R.rate_limit(key, 3, 10_000).ok for _ in range(5)]
    assert results == [True, True, True, False, False]
    # The counter actually lives in Redis (proves the shared store is used).
    assert c.exists(f"rl:{key}") == 1
    c.delete(f"rl:{key}")


# ── Failure policy (no server required) ───────────────────────────────────────

def test_startup_refuses_when_redis_required_but_down(restore_settings):
    settings.node_env, settings.redis_url = "production", DEAD_URL
    R._reset_redis_cache()
    with pytest.raises(RuntimeError, match="Redis is unreachable"):
        R.verify_redis_at_startup()


def test_protected_op_fails_closed_in_production_when_redis_down(restore_settings):
    settings.node_env, settings.redis_url = "production", DEAD_URL
    R._reset_redis_cache()
    # Security-sensitive (login) must NOT silently use the in-process store.
    assert R.rate_limit("login:1.1.1.1", 5, 10_000).ok is False


def test_general_op_degrades_gracefully_in_production_when_redis_down(restore_settings):
    settings.node_env, settings.redis_url = "production", DEAD_URL
    R._reset_redis_cache()
    # Non-sensitive routes stay available (in-process) so an outage isn't a full outage.
    assert R.rate_limit("contact:1.1.1.1", 5, 10_000, category="general").ok is True


def test_dev_falls_back_to_in_process_when_redis_down(restore_settings):
    settings.node_env, settings.redis_url = "development", DEAD_URL
    R._reset_redis_cache()
    # In development even protected ops fall back (convenience, not a prod control).
    assert R.rate_limit("login:2.2.2.2", 5, 10_000).ok is True
