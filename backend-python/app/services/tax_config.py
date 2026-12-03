"""Load tax-year configurations from the database into the pure `YearConfig`
objects the tax engine consumes. Mirrors the original `getTaxYearConfigs`.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.tax import Slab, YearConfig
from ..models import TaxSlab, TaxYear


def _slabs_for(year: TaxYear, category: str) -> list[Slab]:
    rows = [s for s in year.slabs if s.category == category]
    rows.sort(key=lambda s: (s.sort_order, s.lower_bound))
    return [Slab(lower_bound=s.lower_bound, rate=s.rate, fixed_tax=s.fixed_tax) for s in rows]


def to_year_config(year: TaxYear) -> YearConfig:
    return YearConfig(
        year=year.year,
        slabs=_slabs_for(year, "SALARIED"),
        non_salaried_slabs=_slabs_for(year, "NON_SALARIED"),
        surcharge_threshold=year.surcharge_threshold,
        surcharge_rate=year.surcharge_rate,
        non_salaried_surcharge_threshold=year.non_salaried_surcharge_threshold,
        non_salaried_surcharge_rate=year.non_salaried_surcharge_rate,
        company_rate=year.company_rate,
        small_company_rate=year.small_company_rate,
        banking_rate=year.banking_rate,
        min_turnover_rate=year.min_turnover_rate,
    )


def get_year_configs(db: Session, *, published_only: bool = True) -> list[YearConfig]:
    stmt = select(TaxYear)
    if published_only:
        stmt = stmt.where(TaxYear.published.is_(True))
    years = list(db.scalars(stmt).all())
    # Default year first, then newest by `year` string descending.
    years.sort(key=lambda y: (not y.is_default, y.year), reverse=False)
    # Ensure default truly first while keeping stable ordering for the rest.
    years.sort(key=lambda y: (0 if y.is_default else 1, _year_sort_key(y.year)))
    return [to_year_config(y) for y in years]


def _year_sort_key(year: str):
    # "2025-2026" -> sorts so the most recent is first among non-defaults.
    return tuple(-int(p) for p in year.split("-") if p.isdigit()) or (year,)
