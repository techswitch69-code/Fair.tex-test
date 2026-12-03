"""Build the set of ENABLED gateways from settings.

A gateway only appears if its merchant credentials are configured, so an
unconfigured provider is simply invisible — never a broken button.
"""
from __future__ import annotations

from functools import lru_cache

from ..config import settings
from .base import PaymentGateway
from .easypaisa import EasypaisaGateway
from .jazzcash import JazzCashGateway


@lru_cache(maxsize=1)
def _all() -> list[PaymentGateway]:
    live = (settings.payment_env or "sandbox").lower() == "live"
    return [
        JazzCashGateway(
            merchant_id=settings.jazzcash_merchant_id,
            password=settings.jazzcash_password,
            integrity_salt=settings.jazzcash_integrity_salt,
            live=live,
        ),
        EasypaisaGateway(
            store_id=settings.easypaisa_store_id,
            hash_key=settings.easypaisa_hash_key,
            live=live,
        ),
    ]


def enabled_gateways() -> list[PaymentGateway]:
    return [g for g in _all() if g.is_configured()]


def get_gateway(code: str) -> PaymentGateway | None:
    for g in _all():
        if g.code == code and g.is_configured():
            return g
    return None
