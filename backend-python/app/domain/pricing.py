"""Service pricing resolution — a faithful port of `src/lib/pricing.ts`.

Single source of truth for a service's price across the app: resolves the
display label and the amount the server should actually charge, honouring an
active promo window.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

PriceMode = Literal["fixed", "from", "free", "quote"]


@dataclass
class ServicePricing:
    price_mode: str
    price: int | None
    promo_price: int | None
    promo_ends: datetime | str | None
    currency: str
    pricing_active: bool
    price_from: int | None = None  # legacy fallback


@dataclass
class ResolvedPrice:
    mode: PriceMode
    amount: int | None  # None for free/quote
    label: str
    promo_active: bool
    was_amount: int | None
    currency: str


def format_pkr(amount: int | float | None) -> str:
    """Mirror of the frontend formatPKR: 'Rs. 12,000'."""
    if amount is None:
        return "—"
    return f"Rs. {int(round(amount)):,}"


def _promo_live(p: ServicePricing) -> bool:
    if not p.pricing_active or p.promo_price is None:
        return False
    if not p.promo_ends:
        return True
    end = p.promo_ends
    if isinstance(end, str):
        end = datetime.fromisoformat(end.replace("Z", "+00:00"))
    return end.timestamp() * 1000 >= time.time() * 1000


def resolve_price(p: ServicePricing) -> ResolvedPrice:
    currency = p.currency or "PKR"
    mode: PriceMode = p.price_mode if p.price_mode in ("fixed", "from", "free", "quote") else "from"  # type: ignore[assignment]

    if mode == "free":
        return ResolvedPrice("free", 0, "Free", False, None, currency)
    if mode == "quote":
        return ResolvedPrice("quote", None, "Custom quote", False, None, currency)

    base = p.price if p.price is not None else (p.price_from if p.price_from is not None else 0)
    promo = _promo_live(p)
    amount = p.promo_price if promo else base
    prefix = "From " if mode == "from" else ""
    return ResolvedPrice(
        mode=mode,
        amount=amount,
        promo_active=promo,
        was_amount=base if promo else None,
        currency=currency,
        label=f"{prefix}{format_pkr(amount)}",
    )


def chargeable_amount(p: ServicePricing) -> int | None:
    """Amount the server should actually charge (None = quote)."""
    return resolve_price(p).amount
