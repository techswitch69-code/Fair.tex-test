import app.ratelimit as rl
from app.ratelimit import normalize_phone, rate_limit


def setup_function():
    rl._reset_store()


def test_allows_up_to_limit_then_blocks():
    for _ in range(3):
        assert rate_limit("general:k", 3, 60_000).ok is True
    blocked = rate_limit("general:k", 3, 60_000)
    assert blocked.ok is False
    assert blocked.retry_after >= 1


def test_protected_prefix_routes_to_protected_pool():
    rate_limit("login:user:ip", 5, 60_000)
    assert rl._protected  # populated
    assert "login:user:ip" in rl._protected


def test_general_flood_cannot_evict_protected():
    rl._reset_store()
    rl.MAX_PROTECTED_BUCKETS = 10_000
    rate_limit("login:victim", 5, 60_000)  # an active protected limit
    # Shrink the general pool and flood it; protected entry must survive.
    rl.MAX_GENERAL_BUCKETS = 5
    for i in range(50):
        rate_limit(f"general:flood:{i}", 100, 60_000)
    assert "login:victim" in rl._protected
    rl.MAX_GENERAL_BUCKETS = 50_000


def test_protected_fails_closed_at_capacity():
    rl._reset_store()
    rl.MAX_PROTECTED_BUCKETS = 2
    assert rate_limit("login:a", 5, 60_000).ok is True
    assert rate_limit("login:b", 5, 60_000).ok is True
    # Pool full of active entries → a new protected key is denied, not admitted.
    assert rate_limit("login:c", 5, 60_000).ok is False
    rl.MAX_PROTECTED_BUCKETS = 50_000


def test_normalize_phone():
    assert normalize_phone("0300 1234567") == "+923001234567"
    assert normalize_phone("+923001234567") == "+923001234567"
    assert normalize_phone("92-300-1234567") == "+923001234567"
    assert normalize_phone("") is None
    assert normalize_phone("abc") is None


# ── Shared (Redis) backend adapter ────────────────────────────────────────────

class _FakePipeline:
    def __init__(self, store):
        self.store, self.ops = store, []

    def incr(self, k):
        self.ops.append(("incr", k)); return self

    def pttl(self, k):
        self.ops.append(("pttl", k)); return self

    def execute(self):
        out = []
        for op, k in self.ops:
            if op == "incr":
                self.store[k] = self.store.get(k, 0) + 1
                out.append(self.store[k])
            elif op == "pttl":
                out.append(self.ttls.get(k, -1))
        self.ops = []
        return out

    ttls = {}


class _FakeRedis:
    def __init__(self):
        self.store, self.ttls = {}, {}

    def pipeline(self):
        p = _FakePipeline(self.store); p.ttls = self.ttls; return p

    def pexpire(self, k, ms):
        self.ttls[k] = ms


def test_redis_adapter_counts_and_blocks():
    from app.ratelimit import _rate_limit_redis
    client = _FakeRedis()
    # limit 3 in a 60s window
    for i in range(3):
        r = _rate_limit_redis(client, "login:u:ip", 3, 60_000)
        assert r.ok is True
    blocked = _rate_limit_redis(client, "login:u:ip", 3, 60_000)
    assert blocked.ok is False
    assert blocked.retry_after >= 1
    # the key got a TTL set on first hit (so the window actually expires)
    assert client.ttls.get("rl:login:u:ip") == 60_000


def test_redis_adapter_isolates_keys():
    from app.ratelimit import _rate_limit_redis
    client = _FakeRedis()
    assert _rate_limit_redis(client, "k:a", 1, 60_000).ok is True
    assert _rate_limit_redis(client, "k:a", 1, 60_000).ok is False
    # a different key is unaffected
    assert _rate_limit_redis(client, "k:b", 1, 60_000).ok is True
