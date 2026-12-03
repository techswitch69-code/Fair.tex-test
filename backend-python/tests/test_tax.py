from app.domain.tax import Slab, YearConfig, compute_business_tax, compute_tax

# TY2025-26 (Finance Act 2025). Mirrors scripts/seed.py SALARIED_SLABS.
SALARIED = [
    Slab(0, 0.00, 0), Slab(600000, 0.01, 0), Slab(1200000, 0.11, 6000),
    Slab(2200000, 0.23, 116000), Slab(3200000, 0.30, 346000), Slab(4100000, 0.35, 616000),
]
NON_SALARIED = [
    Slab(0, 0.00, 0), Slab(600000, 0.15, 0), Slab(1200000, 0.20, 90000),
    Slab(1600000, 0.30, 170000), Slab(3200000, 0.40, 650000), Slab(5600000, 0.45, 1610000),
]


def cfg():
    return YearConfig(
        year="2025-2026", slabs=SALARIED, non_salaried_slabs=NON_SALARIED,
        surcharge_threshold=10_000_000, surcharge_rate=0.09,          # salaried 9% (Finance Act 2025)
        non_salaried_surcharge_threshold=10_000_000, non_salaried_surcharge_rate=0.10,
        company_rate=0.29, small_company_rate=0.20, banking_rate=0.39, min_turnover_rate=0.0125,
    )


def test_salaried_progressive_band():
    r = compute_tax(cfg(), annual_income=2_400_000)
    assert r["annualTax"] == 162000.0       # 116000 + 0.23*(2.4m - 2.2m)
    assert r["monthlyTax"] == 13500.0
    assert r["annualTakeHome"] == 2_238_000.0
    assert r["effectiveRate"] == 6.75


def test_salaried_zero_band():
    r = compute_tax(cfg(), annual_income=500_000)
    assert r["annualTax"] == 0.0
    assert r["effectiveRate"] == 0


def test_salaried_monthly_input_equals_annualised():
    r = compute_tax(cfg(), monthly_salary=200_000)   # 2.4m/yr
    assert r["annualIncome"] == 2_400_000.0
    assert r["annualTax"] == 162000.0


def test_salaried_surcharge_applies_over_threshold():
    r = compute_tax(cfg(), annual_income=12_000_000)
    # base = 616000 + 0.35*(12m - 4.1m) = 616000 + 2,765,000 = 3,381,000
    # surcharge = 9% of base = 304,290 ; total = 3,685,290
    assert r["surcharge"] == 304290.0
    assert r["annualTax"] == 3_685_290.0


def test_business_individual_uses_non_salaried_schedule():
    r = compute_business_tax(cfg(), entity="individual", annual_profit=2_000_000)
    # band: >=1.6m -> (0.30, fixed 170000); base = 170000 + 0.30*(2m-1.6m)=290000
    assert r["method"] == "slabs"
    assert r["baseTax"] == 290000.0
    assert r["appliedRate"] == 0.30
    assert r["appliedBand"] == 1_600_000


def test_company_takes_higher_of_corporate_and_minimum():
    r = compute_business_tax(cfg(), entity="company", annual_profit=2_000_000, turnover=10_000_000)
    assert r["corporateTax"] == 580000.0      # 0.29 * 2m
    assert r["minimumTax"] == 125000.0        # 0.0125 * 10m
    assert r["method"] == "corporate"
    assert r["annualTax"] == 580000.0


def test_company_minimum_turnover_wins_on_thin_margin():
    r = compute_business_tax(cfg(), entity="company", annual_profit=100_000, turnover=50_000_000)
    assert r["method"] == "minimum_turnover"
    assert r["annualTax"] == 625000.0         # 0.0125 * 50m > 0.29 * 100k


# ── BUG 14: edge cases (zero / negative / large / rounding) ────────────────────

def test_negative_income_clamps_to_zero_tax():
    # A negative income must never produce a negative or nonzero tax.
    r = compute_tax(cfg(), annual_income=-500000)
    assert r["annualTax"] == 0.0
    assert r["annualTax"] >= 0


def test_zero_income_is_zero_tax():
    r = compute_tax(cfg(), annual_income=0)
    assert r["annualTax"] == 0.0


def test_large_income_computes_without_overflow():
    # 1 billion salaried: top band 0.35 over 4.1M + fixed 616k, plus 9% surcharge.
    r = compute_tax(cfg(), annual_income=1_000_000_000)
    base = 616000 + 0.35 * (1_000_000_000 - 4_100_000)
    expected = round((base * 1.09) * 100) / 100  # surcharge over threshold
    assert r["annualTax"] == expected
    assert r["annualTax"] > 0


def test_negative_business_profit_clamps():
    r = compute_business_tax(cfg(), entity="individual", annual_profit=-1000, turnover=0)
    assert r["annualTax"] == 0.0


def test_monthly_tax_is_annual_over_twelve():
    r = compute_tax(cfg(), annual_income=5_000_000)
    assert r["monthlyTax"] == round((r["annualTax"] / 12) * 100) / 100
