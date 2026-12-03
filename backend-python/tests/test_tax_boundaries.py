"""Boundary-value tests for every tax slab edge.

These bind to the ACTUAL seeded schedule (scripts.seed) so a change to the
shipped rates is caught here, and verify the engine at each slab's lower bound,
one rupee below it, and one rupee above it, against an independent re-computation
of the progressive-slab formula. Source of the seeded rates: Finance Act 2025
(TY2025-26); see scripts/seed.py for the citation.
"""
from __future__ import annotations

import pytest

from app.domain.tax import Slab, YearConfig, compute_business_tax, compute_tax
from scripts.seed import NON_SALARIED_SLABS, SALARIED_SLABS, SALARIED_SLABS_2027


def _slabs(raw):
    return [Slab(lb, rate, fixed) for (lb, rate, fixed) in raw]


def _cfg():
    return YearConfig(
        year="2025-2026", slabs=_slabs(SALARIED_SLABS), non_salaried_slabs=_slabs(NON_SALARIED_SLABS),
        surcharge_threshold=10_000_000, surcharge_rate=0.09,
        non_salaried_surcharge_threshold=10_000_000, non_salaried_surcharge_rate=0.10,
        company_rate=0.29, small_company_rate=0.20, banking_rate=0.39, min_turnover_rate=0.0125,
    )


def _expected_slab_tax(income, raw):
    """Independent re-implementation of the progressive-slab lookup."""
    slabs = sorted(raw, key=lambda s: s[0])
    applicable = slabs[0]
    for lb, rate, fixed in slabs:
        if income >= lb:
            applicable = (lb, rate, fixed)
        else:
            break
    lb, rate, fixed = applicable
    return fixed + rate * (income - lb)


# ── Salaried: exact boundary, just-below, just-above every slab edge ──────────

@pytest.mark.parametrize("income", [
    0, 1, 599_999, 600_000, 600_001,
    1_199_999, 1_200_000, 1_200_001,
    2_199_999, 2_200_000, 2_200_001,
    3_199_999, 3_200_000, 3_200_001,
    4_099_999, 4_100_000, 4_100_001,
    7_500_000, 9_999_999, 10_000_000, 10_000_001, 25_000_000,
])
def test_salaried_boundaries_match_independent_formula(income):
    cfg = _cfg()
    r = compute_tax(cfg, annual_income=income)
    base = _expected_slab_tax(income, SALARIED_SLABS)
    surcharge = base * 0.09 if income > 10_000_000 else 0.0
    expected = round((base + surcharge) * 100) / 100
    assert r["annualTax"] == expected, f"income={income}"
    assert r["annualTax"] >= 0


def test_salaried_known_anchor_points():
    cfg = _cfg()
    # Exempt ceiling: no tax at exactly 600,000.
    assert compute_tax(cfg, annual_income=600_000)["annualTax"] == 0.0
    # 1% band: at 1,200,000 tax == 1% of 600,000 == 6,000.
    assert compute_tax(cfg, annual_income=1_200_000)["annualTax"] == 6000.0
    # Start of each higher band equals the published base tax.
    assert compute_tax(cfg, annual_income=2_200_000)["annualTax"] == 116000.0
    assert compute_tax(cfg, annual_income=3_200_000)["annualTax"] == 346000.0
    assert compute_tax(cfg, annual_income=4_100_000)["annualTax"] == 616000.0


# ── Non-salaried / AOP boundaries ─────────────────────────────────────────────

@pytest.mark.parametrize("profit", [
    0, 599_999, 600_000, 600_001,
    1_199_999, 1_200_000, 1_200_001,
    1_599_999, 1_600_000, 1_600_001,
    3_199_999, 3_200_000, 3_200_001,
    5_599_999, 5_600_000, 5_600_001,
    10_000_000, 10_000_001,
])
def test_non_salaried_boundaries_match_independent_formula(profit):
    cfg = _cfg()
    r = compute_business_tax(cfg, entity="individual", annual_profit=profit)
    base = _expected_slab_tax(profit, NON_SALARIED_SLABS)
    surcharge = base * 0.10 if profit > 10_000_000 else 0.0
    expected = round((base + surcharge) * 100) / 100
    assert r["annualTax"] == expected, f"profit={profit}"


# ── Corporate: higher-of corporate vs minimum-turnover, at the crossover ──────

def test_company_crossover_between_corporate_and_minimum_tax():
    cfg = _cfg()
    # corporate (29%) vs minimum turnover (1.25%): crossover where 0.29*profit == 0.0125*turnover.
    # turnover 50m -> min = 625,000; profit 2,155,172 -> corporate ≈ 625,000.
    low = compute_business_tax(cfg, entity="company", annual_profit=1_000_000, turnover=50_000_000)
    assert low["method"] == "minimum_turnover" and low["annualTax"] == 625000.0
    high = compute_business_tax(cfg, entity="company", annual_profit=3_000_000, turnover=50_000_000)
    assert high["method"] == "corporate" and high["annualTax"] == 870000.0  # 0.29 * 3m


def test_small_company_and_banking_rates():
    cfg = _cfg()
    assert compute_business_tax(cfg, entity="small_company", annual_profit=1_000_000)["annualTax"] == 200000.0
    assert compute_business_tax(cfg, entity="banking", annual_profit=1_000_000)["annualTax"] == 390000.0


# ── TY2026-27 (Finance Act 2026): 8 salaried bands, surcharge abolished ───────

def _cfg_2027():
    return YearConfig(
        year="2026-2027", slabs=_slabs(SALARIED_SLABS_2027), non_salaried_slabs=_slabs(NON_SALARIED_SLABS),
        surcharge_threshold=10_000_000, surcharge_rate=0.0,   # salaried surcharge abolished
        non_salaried_surcharge_threshold=10_000_000, non_salaried_surcharge_rate=0.10,
        company_rate=0.29, small_company_rate=0.20, banking_rate=0.39, min_turnover_rate=0.0125,
    )


@pytest.mark.parametrize("income", [
    0, 599_999, 600_000, 600_001,
    1_199_999, 1_200_000, 1_200_001,
    2_199_999, 2_200_000, 2_200_001,
    3_199_999, 3_200_000, 3_200_001,
    4_099_999, 4_100_000, 4_100_001,
    5_599_999, 5_600_000, 5_600_001,
    6_999_999, 7_000_000, 7_000_001,
    12_000_000, 25_000_000,
])
def test_salaried_2027_boundaries_match_independent_formula(income):
    cfg = _cfg_2027()
    r = compute_tax(cfg, annual_income=income)
    base = _expected_slab_tax(income, SALARIED_SLABS_2027)
    # Surcharge abolished for salaried in TY2026-27 → tax is the slab amount, no add-on.
    assert r["annualTax"] == round(base * 100) / 100, f"income={income}"


def test_salaried_2027_anchor_points_and_no_surcharge():
    cfg = _cfg_2027()
    assert compute_tax(cfg, annual_income=600_000)["annualTax"] == 0.0
    assert compute_tax(cfg, annual_income=1_200_000)["annualTax"] == 6000.0       # 1% band
    assert compute_tax(cfg, annual_income=3_200_000)["annualTax"] == 316000.0     # 20% band base
    assert compute_tax(cfg, annual_income=7_000_000)["annualTax"] == 1424000.0    # start of 35% band
    # Well above the old 10m surcharge threshold → NO surcharge now (abolished).
    r = compute_tax(cfg, annual_income=12_000_000)
    assert r["surcharge"] == 0.0
    assert r["annualTax"] == round((1424000 + 0.35 * (12_000_000 - 7_000_000)) * 100) / 100
