from datetime import datetime, timedelta

from app.domain.pricing import ServicePricing, chargeable_amount, format_pkr, resolve_price


def _p(**kw):
    base = dict(price_mode="from", price=3900, promo_price=None, promo_ends=None,
                currency="PKR", pricing_active=True, price_from=None)
    base.update(kw)
    return ServicePricing(**base)


def test_from_label_and_amount():
    r = resolve_price(_p(price_mode="from", price=3900))
    assert r.amount == 3900
    assert r.label == "From Rs. 3,900"
    assert r.promo_active is False


def test_fixed_label():
    r = resolve_price(_p(price_mode="fixed", price=12000))
    assert r.label == "Rs. 12,000"


def test_free_and_quote():
    assert resolve_price(_p(price_mode="free")).amount == 0
    assert resolve_price(_p(price_mode="quote")).amount is None
    assert chargeable_amount(_p(price_mode="quote")) is None


def test_active_promo_overrides_base():
    r = resolve_price(_p(price=5000, promo_price=3500, promo_ends=datetime.utcnow() + timedelta(days=5)))
    assert r.promo_active is True
    assert r.amount == 3500
    assert r.was_amount == 5000


def test_expired_promo_ignored():
    r = resolve_price(_p(price=5000, promo_price=3500, promo_ends=datetime.utcnow() - timedelta(days=1)))
    assert r.promo_active is False
    assert r.amount == 5000


def test_promo_ignored_when_pricing_inactive():
    r = resolve_price(_p(price=5000, promo_price=3500, pricing_active=False))
    assert r.promo_active is False
    assert r.amount == 5000


def test_legacy_price_from_fallback():
    r = resolve_price(_p(price=None, price_from=2500))
    assert r.amount == 2500


def test_format_pkr():
    assert format_pkr(1234567) == "Rs. 1,234,567"
    assert format_pkr(None) == "—"
