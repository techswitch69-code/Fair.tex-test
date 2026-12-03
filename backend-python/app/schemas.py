"""Pydantic request/response models for the API."""
from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, Field

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _valid_email(v: str) -> str:
    v = v.strip()
    if not _EMAIL_RE.match(v) or len(v) > 254:
        raise ValueError("Enter a valid email address.")
    return v


# Format-only email check (matches the original zod `.email()`: reserved TLDs
# like .test/.example are accepted, unlike pydantic's EmailStr).
EmailStr = Annotated[str, AfterValidator(_valid_email)]


# ── Auth ──────────────────────────────────────────────────────────────────────
class RegisterIn(BaseModel):
    fullName: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    phone: str | None = Field(default=None, max_length=40)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    id: str
    fullName: str
    email: str
    role: str
    accountStatus: str
    emailVerified: bool
    phoneVerified: bool

    @classmethod
    def from_model(cls, u) -> "UserOut":
        return cls(
            id=u.id, fullName=u.full_name, email=u.email, role=u.role,
            accountStatus=u.account_status, emailVerified=u.email_verified,
            phoneVerified=u.phone_verified,
        )


# ── Tax calculator ──────────────────────────────────────────────────────────
class TaxIn(BaseModel):
    mode: Literal["salaried", "business"] | None = "salaried"
    year: str | None = None
    monthlySalary: float | str | None = None
    annualIncome: float | str | None = None
    entity: str | None = None
    annualProfit: float | str | None = None
    turnover: float | str | None = None


# ── Applications ──────────────────────────────────────────────────────────────
class ApplicationCreateIn(BaseModel):
    serviceSlug: str
    packageSlug: str | None = None
    taxYear: str | None = None
    formData: dict[str, Any] | None = None


class ApplicationOut(BaseModel):
    reference: str
    status: str
    serviceId: str
    packageId: str | None
    amount: int
    taxYear: str | None


# ── Payments ──────────────────────────────────────────────────────────────────
class PaymentAccountOut(BaseModel):
    id: str
    displayName: str
    provider: str
    accountHolder: str | None
    accountNumber: str | None
    iban: str | None
    instructions: str | None


class RejectPaymentIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


# ── Tokens ────────────────────────────────────────────────────────────────────
class RedeemIn(BaseModel):
    code: str = Field(min_length=3, max_length=64)
