"""Public tax calculator endpoint — port of `src/app/api/tax/route.ts`.

Only PUBLISHED tax years are ever usable here. Input is validated and bounded
against absurd/overflow values before the pure engine runs.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from sqlalchemy import select

from ..database import get_db
from ..domain.tax import compute_business_tax, compute_tax
from ..models import TaxYear
from ..schemas import TaxIn
from ..services.tax_config import get_year_configs

router = APIRouter(prefix="/api/tax", tags=["tax"])


@router.get("/years")
def published_years(db: Session = Depends(get_db)):
    """Published tax years for public selectors (apply wizard, calculator)."""
    rows = db.scalars(
        select(TaxYear).where(TaxYear.published.is_(True))
        .order_by(TaxYear.is_default.desc(), TaxYear.year.desc())
    ).all()
    return {"years": [{"year": y.year, "label": y.label, "isDefault": y.is_default} for y in rows]}

_ENTITIES = {"individual", "aop", "company", "small_company", "banking"}
_MAX_AMOUNT = 1_000_000_000_000  # Rs 1 trillion


def _bad_number(n) -> bool:
    try:
        v = float(n)
    except (TypeError, ValueError):
        return True
    return not (v == v) or v in (float("inf"), float("-inf")) or v < 0 or v > _MAX_AMOUNT


@router.post("")
def calculate(body: TaxIn, db: Session = Depends(get_db)):
    configs = get_year_configs(db, published_only=True)
    if not configs:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No published tax years are available.")

    year = body.year or configs[0].year
    config = next((c for c in configs if c.year == year), None)
    if body.year and not config:
        # Non-existent or unpublished year — rejected the same way either way.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That tax year is not available.")
    cfg = config or configs[0]

    if body.mode == "business":
        if body.entity not in _ENTITIES:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid entity type.")
        if body.annualProfit not in (None, "") and _bad_number(body.annualProfit):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Annual profit must be a positive number.")
        if body.turnover not in (None, "") and _bad_number(body.turnover):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Turnover must be a positive number.")
        return compute_business_tax(
            cfg,
            entity=body.entity,  # type: ignore[arg-type]
            annual_profit=float(body.annualProfit) if body.annualProfit not in (None, "") else 0,
            turnover=float(body.turnover) if body.turnover not in (None, "") else None,
        )

    # Salaried (default)
    if body.monthlySalary not in (None, "") and _bad_number(body.monthlySalary):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Salary must be a positive number.")
    if body.annualIncome not in (None, "") and _bad_number(body.annualIncome):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Income must be a positive number.")
    monthly = float(body.monthlySalary) if body.monthlySalary not in (None, "") else 0
    annual = float(body.annualIncome) if body.annualIncome not in (None, "") else None
    return compute_tax(cfg, monthly_salary=monthly, annual_income=annual)
