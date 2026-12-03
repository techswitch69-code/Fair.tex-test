"""Income-tax computation (Pakistan / FBR) — a faithful port of `src/lib/tax.ts`.

All rates come from the database (TaxYear + TaxSlab); this module only does the
arithmetic given a set of slabs/rates. The rounding (`r2`) and slab-selection
logic match the TypeScript original exactly so results are identical.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

BusinessEntity = Literal["individual", "aop", "company", "small_company", "banking"]


@dataclass(frozen=True)
class Slab:
    lower_bound: float
    rate: float
    fixed_tax: float


@dataclass
class YearConfig:
    year: str
    slabs: list[Slab]  # salaried schedule
    non_salaried_slabs: list[Slab] = field(default_factory=list)
    surcharge_threshold: float | None = None
    surcharge_rate: float | None = None
    non_salaried_surcharge_threshold: float | None = None
    non_salaried_surcharge_rate: float | None = None
    company_rate: float | None = None
    small_company_rate: float | None = None
    banking_rate: float | None = None
    min_turnover_rate: float | None = None


def _r2(x: float) -> float:
    # Matches JS: Math.round(x * 100) / 100.
    return round(x * 100) / 100


def _slab_tax(income: float, slabs: list[Slab]) -> float:
    sorted_slabs = sorted(slabs, key=lambda s: s.lower_bound)
    applicable = sorted_slabs[0] if sorted_slabs else Slab(0, 0, 0)
    for slab in sorted_slabs:
        if income >= slab.lower_bound:
            applicable = slab
        else:
            break
    return applicable.fixed_tax + applicable.rate * (income - applicable.lower_bound)


def _build_result(year: str, income: float, base: float, surcharge: float) -> dict:
    total = base + surcharge
    return {
        "year": year,
        "annualIncome": _r2(income),
        "monthlyIncome": _r2(income / 12),
        "annualTax": _r2(total),
        "monthlyTax": _r2(total / 12),
        "surcharge": _r2(surcharge),
        "annualTakeHome": _r2(income - total),
        "monthlyTakeHome": _r2((income - total) / 12),
        "effectiveRate": _r2((total / income) * 100) if income > 0 else 0,
    }


def compute_tax(config: YearConfig, *, monthly_salary: float | None = None,
                annual_income: float | None = None) -> dict:
    """Salaried individual tax."""
    income = max(0.0, annual_income if annual_income is not None else (monthly_salary or 0) * 12)
    base = _slab_tax(income, config.slabs)
    surcharge = 0.0
    if config.surcharge_threshold and config.surcharge_rate and income > config.surcharge_threshold:
        surcharge = base * config.surcharge_rate
    return _build_result(config.year, income, base, surcharge)


def compute_business_tax(config: YearConfig, *, entity: BusinessEntity,
                         annual_profit: float, turnover: float | None = None) -> dict:
    """Business / AOP / company tax.

    individual & aop → non-salaried progressive slabs (+ surcharge over threshold).
    company types    → higher of (flat corporate rate × profit) and
                       (minimum turnover rate × turnover).
    """
    profit = max(0.0, annual_profit or 0)

    if entity in ("individual", "aop"):
        schedule = config.non_salaried_slabs if config.non_salaried_slabs else config.slabs
        sorted_slabs = sorted(schedule, key=lambda s: s.lower_bound)
        applied = sorted_slabs[0] if sorted_slabs else Slab(0, 0, 0)
        for s in sorted_slabs:
            if profit >= s.lower_bound:
                applied = s
            else:
                break
        base = _slab_tax(profit, schedule)
        surcharge = 0.0
        if (config.non_salaried_surcharge_threshold and config.non_salaried_surcharge_rate
                and profit > config.non_salaried_surcharge_threshold):
            surcharge = base * config.non_salaried_surcharge_rate
        r = _build_result(config.year, profit, base, surcharge)
        r.update({
            "entity": entity,
            "method": "slabs",
            "baseTax": _r2(base),
            "surcharge": _r2(surcharge),
            "afterTaxProfit": r["annualTakeHome"],
            "appliedRate": applied.rate,
            "appliedBand": applied.lower_bound,
        })
        return r

    # Company types
    if entity == "banking":
        rate = config.banking_rate
    elif entity == "small_company":
        rate = config.small_company_rate
    else:
        rate = config.company_rate
    flat_rate = rate if rate is not None else 0.29
    corporate_tax = flat_rate * profit
    turn = max(0.0, turnover or 0)
    minimum_tax = (config.min_turnover_rate if config.min_turnover_rate is not None else 0.0125) * turn
    method = "minimum_turnover" if minimum_tax > corporate_tax else "corporate"
    base = max(corporate_tax, minimum_tax)
    r = _build_result(config.year, profit, base, 0)
    r.update({
        "entity": entity,
        "method": method,
        "baseTax": _r2(base),
        "afterTaxProfit": r["annualTakeHome"],
        "corporateTax": _r2(corporate_tax),
        "minimumTax": _r2(minimum_tax),
        "appliedRate": flat_rate,
        "turnover": _r2(turn),
    })
    return r
