"""In-process fixed-window rate limiter — a faithful port of
`src/lib/rate-limit-core.ts`.

Two isolated pools:
  * protected: security-sensitive limits (login, admin, otp, verify, reset,
    forgot, register, pwchange, redeem, or any caller passing fail_closed=True).
    At capacity it FAILS CLOSED — active protections are never evicted.
  * general: non-sensitive routes; at capacity the oldest entry is evicted.

State is per-process by default: limits reset on restart and are not shared
across instances. Set ``REDIS_URL`` to enforce limits in a shared Redis store so
they hold across every app instance (multi-instance / horizontally-scaled
deployments). If Redis is unreachable at runtime, the limiter falls back to the
in-process store so a Redis outage never locks users out.
"""
from __future__ import annotations

import ipaddress
import logging
import re
import time
from collections import OrderedDict
from dataclasses import dataclass

from .config import settings

log = logging.getLogger("fairtax.ratelimit")

# ── Shared (Redis) backend ────────────────────────────────────────────────────
# When REDIS_URL is set, rate-limit counters live in Redis so limits are shared
# across every app instance. In PRODUCTION a configured Redis is mandatory
# (settings.redis_required): startup fails if it can't connect, and if Redis
# becomes unreachable at runtime security-sensitive limits FAIL CLOSED rather
# than silently dropping to the per-process store. In development the in-process
# store remains a convenient fallback.
_redis_client = None
_redis_ready = False


def _build_client(timeout: float = 1.0):
    import redis  # dependency (pinned in requirements.txt)
    return redis.Redis.from_url(
        settings.redis_url, socket_timeout=timeout,
        socket_connect_timeout=timeout, decode_responses=True)


def _get_redis():
    """Lazily create and cache the Redis client when REDIS_URL is set."""
    global _redis_client, _redis_ready
    if _redis_ready:
        return _redis_client
    _redis_ready = True
    if not settings.redis_url:
        return None
    try:
        _redis_client = _build_client()
        _redis_client.ping()
        log.info("[ratelimit] using shared Redis store")
    except Exception as exc:
        log.warning("[ratelimit] REDIS_URL set but Redis unavailable at init (%s)", exc)
        _redis_client = None
    return _redis_client


def _reset_redis_cache() -> None:
    """Drop the cached client so the next call re-evaluates REDIS_URL (tests)."""
    global _redis_client, _redis_ready
    _redis_client = None
    _redis_ready = False


def verify_redis_at_startup() -> None:
    """Called once at startup. In production, REFUSE to start if a configured
    Redis can't be reached (no silent fallback for a security control). In
    development, log and continue with the in-process store."""
    if not settings.redis_url:
        return
    try:
        _build_client(timeout=2.0).ping()
        log.info("[ratelimit] Redis connectivity verified at startup")
    except Exception as exc:
        if settings.is_production:
            raise RuntimeError(
                f"REDIS_URL is set but Redis is unreachable ({exc}). Refusing to start in "
                "production: shared rate limiting is a required security control."
            ) from exc
        log.warning("[ratelimit] Redis configured but unreachable (%s); using in-process store (dev)", exc)


def redis_health() -> dict:
    """Live Redis status for the health endpoint (fresh short-timeout ping)."""
    if not settings.redis_url:
        return {"configured": False, "reachable": None, "required": settings.redis_required}
    try:
        _build_client(timeout=1.0).ping()
        return {"configured": True, "reachable": True, "required": settings.redis_required}
    except Exception as exc:
        return {"configured": True, "reachable": False, "required": settings.redis_required,
                "error": str(exc)}


# ── DB-backed shared store (the free, no-Redis alternative) ───────────────────
import random  # noqa: E402

_last_db_sweep = 0.0


def _rate_limit_db(key: str, limit: int, window_ms: int) -> "RateLimitResult":
    """Fixed-window counter in Postgres via an atomic INSERT ... ON CONFLICT.

    Uses its own short-lived session (the limiter is called outside request
    handlers). The single upsert statement resets the window when it has
    elapsed and otherwise increments, so it is safe under concurrency and
    shared across instances. Expired rows are swept opportunistically.
    """
    global _last_db_sweep
    from sqlalchemy import text as _text  # local import avoids any import cycle

    from .database import SessionLocal
    window_s = max(window_ms, 1) / 1000.0
    sql = _text(
        """
        INSERT INTO rate_limits (key, count, reset_at)
        VALUES (:k, 1, now() + make_interval(secs => :w))
        ON CONFLICT (key) DO UPDATE SET
            count = CASE WHEN rate_limits.reset_at <= now() THEN 1 ELSE rate_limits.count + 1 END,
            reset_at = CASE WHEN rate_limits.reset_at <= now()
                            THEN now() + make_interval(secs => :w) ELSE rate_limits.reset_at END
        RETURNING count, EXTRACT(EPOCH FROM (reset_at - now())) AS ttl
        """
    )
    db = SessionLocal()
    try:
        count, ttl = db.execute(sql, {"k": key, "w": window_s}).one()
        # Opportunistic cleanup of expired rows (~1% of calls).
        now = _now_ms()
        if random.random() < 0.01 or now - _last_db_sweep > 300_000:
            db.execute(_text("DELETE FROM rate_limits WHERE reset_at <= now()"))
            _last_db_sweep = now
        db.commit()
    finally:
        db.close()
    retry_after = int(ttl) + 1 if ttl and ttl > 0 else 0
    if count > limit:
        return RateLimitResult(False, 0, retry_after)
    return RateLimitResult(True, max(0, limit - count), 0)


def rate_limit_health() -> dict:
    """Active rate-limit backend + reachability, for the health endpoint."""
    backend = settings.rate_limit_backend
    if backend == "redis":
        return {"backend": "redis", **{k: v for k, v in redis_health().items() if k != "required"}}
    if backend == "db":
        try:
            from sqlalchemy import text as _text
            from .database import SessionLocal
            db = SessionLocal()
            try:
                db.execute(_text("SELECT 1"))
            finally:
                db.close()
            return {"backend": "db", "reachable": True}
        except Exception as exc:  # noqa: BLE001
            return {"backend": "db", "reachable": False, "error": str(exc)}
    return {"backend": "memory", "reachable": True}


def verify_rate_limit_backend_at_startup() -> None:
    """Startup check for the active backend. In production, a configured Redis
    must be reachable (it was explicitly chosen); the DB backend is verified by
    migrations; pure in-process in production is warned about, not fatal."""
    backend = settings.rate_limit_backend
    if backend == "redis":
        verify_redis_at_startup()
    elif backend == "memory" and settings.is_production:
        log.warning("[ratelimit] using in-process store in production (no REDIS_URL/DATABASE_URL) — "
                    "limits won't be shared across instances or survive restarts")


def _rate_limit_redis(client, key: str, limit: int, window_ms: int) -> "RateLimitResult":
    """Fixed-window counter in Redis (atomic INCR + PEXPIRE on first hit)."""
    rkey = f"rl:{key}"
    pipe = client.pipeline()
    pipe.incr(rkey)
    pipe.pttl(rkey)
    count, pttl = pipe.execute()
    if count == 1 or pttl is None or pttl < 0:
        client.pexpire(rkey, window_ms)
        pttl = window_ms
    if count > limit:
        return RateLimitResult(False, 0, int(-(-pttl // 1000)))
    return RateLimitResult(True, limit - count, 0)

_protected: "OrderedDict[str, _Entry]" = OrderedDict()
_general: "OrderedDict[str, _Entry]" = OrderedDict()

_PROTECTED_PREFIXES = (
    "login:", "admin:", "otp:", "verify:", "reset:", "forgot:",
    "register:", "pwchange:", "redeem:",
)

MAX_PROTECTED_BUCKETS = 50_000
MAX_GENERAL_BUCKETS = 50_000
_SWEEP_INTERVAL_MS = 60_000

_last_protected_sweep = time.time() * 1000
_last_general_sweep = time.time() * 1000


@dataclass
class _Entry:
    count: int
    reset_at: float  # epoch ms


@dataclass
class RateLimitResult:
    ok: bool
    remaining: int
    retry_after: int  # seconds


def _now_ms() -> float:
    return time.time() * 1000


def _is_protected(key: str, *, fail_closed: bool = False, category: str | None = None) -> bool:
    if category == "security" or fail_closed:
        return True
    if category == "general":
        return False
    return any(key.startswith(p) for p in _PROTECTED_PREFIXES)


def _sweep_expired(store: "OrderedDict[str, _Entry]", now: float) -> None:
    expired = [k for k, e in store.items() if e.reset_at <= now]
    for k in expired:
        del store[k]


def rate_limit(key: str, limit: int, window_ms: int, *,
               fail_closed: bool = False, category: str | None = None) -> RateLimitResult:
    global _last_protected_sweep, _last_general_sweep

    protected = _is_protected(key, fail_closed=fail_closed, category=category)
    backend = settings.rate_limit_backend
    fail_closed_prod = settings.is_production and protected

    # Shared store (survives restarts / shared across instances). On an error in
    # the chosen backend, a security-sensitive limit in production FAILS CLOSED —
    # it never silently drops to the weaker per-process store. Development, and
    # non-sensitive routes, fall back so an outage can't lock the whole site out.
    if backend == "redis":
        client = _get_redis()
        if client is None:
            if fail_closed_prod:
                log.error("[ratelimit] Redis unavailable; failing CLOSED for '%s'", key)
                return RateLimitResult(False, 0, int(-(-window_ms // 1000)))
        else:
            try:
                return _rate_limit_redis(client, key, limit, window_ms)
            except Exception as exc:
                _reset_redis_cache()
                if fail_closed_prod:
                    log.error("[ratelimit] Redis error (%s); failing CLOSED for '%s'", exc, key)
                    return RateLimitResult(False, 0, int(-(-window_ms // 1000)))
                log.warning("[ratelimit] Redis error (%s); falling back to in-process", exc)
    elif backend == "db":
        try:
            return _rate_limit_db(key, limit, window_ms)
        except Exception as exc:
            if fail_closed_prod:
                log.error("[ratelimit] DB rate-limit error (%s); failing CLOSED for '%s'", exc, key)
                return RateLimitResult(False, 0, int(-(-window_ms // 1000)))
            log.warning("[ratelimit] DB rate-limit error (%s); falling back to in-process", exc)

    now = _now_ms()
    store = _protected if protected else _general
    max_cap = MAX_PROTECTED_BUCKETS if protected else MAX_GENERAL_BUCKETS

    if protected:
        if now - _last_protected_sweep >= _SWEEP_INTERVAL_MS:
            _sweep_expired(_protected, now)
            _last_protected_sweep = now
    else:
        if now - _last_general_sweep >= _SWEEP_INTERVAL_MS:
            _sweep_expired(_general, now)
            _last_general_sweep = now

    e = store.get(key)
    if e and e.reset_at > now:
        if e.count >= limit:
            return RateLimitResult(False, 0, int(-(-(e.reset_at - now) // 1000)))
        e.count += 1
        return RateLimitResult(True, limit - e.count, 0)

    if len(store) >= max_cap:
        _sweep_expired(store, now)
        if protected:
            _last_protected_sweep = now
        else:
            _last_general_sweep = now
        if len(store) >= max_cap:
            if protected:
                # Fail CLOSED: never evict an active security protection.
                return RateLimitResult(False, 0, int(-(-window_ms // 1000)))
            # General pool: evict oldest.
            store.popitem(last=False)

    store[key] = _Entry(count=1, reset_at=now + window_ms)
    return RateLimitResult(True, limit - 1, 0)


# ── Client IP resolution (spoofing-resistant) ────────────────────────────────

def _trusted_proxy_hops() -> int:
    n = settings.trusted_proxy_hops
    return n if isinstance(n, int) and n >= 1 else 1


def _valid_ip(s: str) -> bool:
    if not s:
        return False
    try:
        ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


def ip_of(headers) -> str:
    """Resolve the client IP WITHOUT trusting client-supplied values.

    `headers` is any mapping with case-insensitive `.get(name)` (Starlette's
    request.headers qualifies). Trusted proxies APPEND the observed address to
    X-Forwarded-For, so the real client is the Nth entry from the right.
    """
    hops = _trusted_proxy_hops()
    xff = headers.get("x-forwarded-for")
    if xff:
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        if parts:
            idx = min(len(parts) - 1, max(0, len(parts) - hops))
            ip = parts[idx]
            if _valid_ip(ip):
                return ip
    real = headers.get("x-real-ip")
    if real and _valid_ip(real.strip()):
        return real.strip()
    return "unknown"


_PHONE_CLEAN = re.compile(r"[\s\-()]")
_E164 = re.compile(r"^\+\d{8,15}$")


def normalize_phone(raw: str) -> str | None:
    """Normalize a Pakistani phone number toward E.164 (+92XXXXXXXXXX)."""
    s = _PHONE_CLEAN.sub("", raw or "")
    if not s:
        return None
    if s.startswith("+"):
        return s if _E164.match(s) else None
    if s.startswith("0092"):
        s = "+" + s[2:]
    elif s.startswith("92"):
        s = "+" + s
    elif s.startswith("0"):
        s = "+92" + s[1:]
    else:
        s = "+92" + s
    return s if _E164.match(s) else None


# ── Test helpers ──────────────────────────────────────────────────────────────

def _reset_store() -> None:
    _protected.clear()
    _general.clear()


def _store_size() -> int:
    return len(_protected) + len(_general)
