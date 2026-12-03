"""SQLAlchemy models mirroring the original Drizzle schema (src/server/db/schema.ts).

Table and column names match the TypeScript schema exactly (snake_case), so this
backend can own a fresh database with the same shape the frontend expects. Native
PostgreSQL enum types reuse the original names (role, app_status, ...).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean, DateTime, Enum, Float, ForeignKey, Integer, String, Text, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import Index

from .database import Base
from .ids import create_id

# ── Enum value sets (names match the PG enum types created by Drizzle) ────────
ROLE = Enum("CUSTOMER", "STAFF", "ADMIN", name="role")
APP_STATUS = Enum(
    "DRAFT", "SUBMITTED", "UNDER_REVIEW", "DOCUMENTS_REQUIRED", "PAYMENT_PENDING",
    "PROCESSING", "READY_FOR_APPROVAL", "APPROVED", "COMPLETED", "REJECTED", "CANCELLED",
    name="app_status",
)
PAYMENT_STATUS = Enum("PENDING", "PAID", "FAILED", "REFUNDED", "REJECTED", name="payment_status")
CONSULT_STATUS = Enum("NEW", "SCHEDULED", "DONE", name="consult_status")
ENTITLEMENT_STATUS = Enum("LOCKED", "PAYMENT_PENDING", "ACTIVE", "EXPIRED", "REVOKED", name="entitlement_status")
ENTITLEMENT_SOURCE = Enum("PAID", "ADMIN", "TOKEN", "FREE", name="entitlement_source")
TOKEN_TYPE = Enum("FREE_ACCESS", "PERCENT_DISCOUNT", "FIXED_DISCOUNT", name="token_type")


def _pk() -> Mapped[str]:
    return mapped_column(String, primary_key=True, default=create_id)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    full_name: Mapped[str] = mapped_column("full_name", Text, nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    phone: Mapped[str | None] = mapped_column(Text)
    cnic: Mapped[str | None] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    province: Mapped[str | None] = mapped_column(Text)
    password_hash: Mapped[str] = mapped_column("password_hash", Text, nullable=False)
    role: Mapped[str] = mapped_column(ROLE, nullable=False, server_default="CUSTOMER")
    email_verified: Mapped[bool] = mapped_column("email_verified", Boolean, nullable=False, server_default=text("false"))
    phone_verified: Mapped[bool] = mapped_column("phone_verified", Boolean, nullable=False, server_default=text("false"))
    account_status: Mapped[str] = mapped_column("account_status", Text, nullable=False, server_default="ACTIVE")
    verify_method: Mapped[str] = mapped_column("verify_method", Text, nullable=False, server_default="email")
    session_version: Mapped[int] = mapped_column("session_version", Integer, nullable=False, server_default="1")
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())


class PasswordReset(Base):
    __tablename__ = "password_resets"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    user_id: Mapped[str] = mapped_column("user_id", ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column("expires_at", DateTime, nullable=False)
    used: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())


class Service(Base):
    __tablename__ = "services"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    slug: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False, server_default="Business")
    icon: Mapped[str] = mapped_column(Text, nullable=False, server_default="file-text")
    short_desc: Mapped[str] = mapped_column("short_desc", Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    features: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    requirements: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    completion_time: Mapped[str | None] = mapped_column("completion_time", Text)
    process_steps: Mapped[list] = mapped_column("process_steps", JSONB, nullable=False, server_default="[]")
    price_from: Mapped[int | None] = mapped_column("price_from", Integer)
    price_mode: Mapped[str] = mapped_column("price_mode", Text, nullable=False, server_default="from")
    price: Mapped[int | None] = mapped_column(Integer)
    promo_price: Mapped[int | None] = mapped_column("promo_price", Integer)
    promo_ends: Mapped[datetime | None] = mapped_column("promo_ends", DateTime)
    currency: Mapped[str] = mapped_column(Text, nullable=False, server_default="PKR")
    pricing_active: Mapped[bool] = mapped_column("pricing_active", Boolean, nullable=False, server_default=text("true"))
    faqs: Mapped[list | None] = mapped_column(JSONB, server_default="[]")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    sort_order: Mapped[int] = mapped_column("sort_order", Integer, nullable=False, server_default="0")


class Package(Base):
    __tablename__ = "packages"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    service_id: Mapped[str | None] = mapped_column("service_id", ForeignKey("services.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    price: Mapped[int] = mapped_column(Integer, nullable=False)
    processing_time: Mapped[str] = mapped_column("processing_time", Text, nullable=False)
    support_level: Mapped[str] = mapped_column("support_level", Text, nullable=False)
    tagline: Mapped[str | None] = mapped_column(Text)
    features: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    popular: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    sort_order: Mapped[int] = mapped_column("sort_order", Integer, nullable=False, server_default="0")
    service: Mapped["Service"] = relationship("Service", lazy="joined")


class Application(Base):
    __tablename__ = "applications"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    reference: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    user_id: Mapped[str] = mapped_column("user_id", ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    service_id: Mapped[str] = mapped_column("service_id", ForeignKey("services.id"), nullable=False)
    package_id: Mapped[str | None] = mapped_column("package_id", ForeignKey("packages.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(APP_STATUS, nullable=False, server_default="DRAFT")
    tax_year: Mapped[str | None] = mapped_column("tax_year", Text)
    amount: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    form_data: Mapped[dict | None] = mapped_column("form_data", JSONB, server_default="{}")
    assigned_to_id: Mapped[str | None] = mapped_column("assigned_to_id", ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column("updated_at", DateTime, nullable=False, server_default=func.now())


class StatusEvent(Base):
    __tablename__ = "status_events"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    application_id: Mapped[str] = mapped_column("application_id", ForeignKey("applications.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(APP_STATUS, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    by_admin: Mapped[bool] = mapped_column("by_admin", Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    application_id: Mapped[str] = mapped_column("application_id", ForeignKey("applications.id", ondelete="CASCADE"), nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    file_name: Mapped[str] = mapped_column("file_name", Text, nullable=False)
    storage_key: Mapped[str] = mapped_column("storage_key", Text, nullable=False)
    storage_driver: Mapped[str] = mapped_column("storage_driver", Text, nullable=False, server_default="local")
    mime_type: Mapped[str] = mapped_column("mime_type", Text, nullable=False, server_default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column("size_bytes", Integer, nullable=False, server_default="0")
    uploaded_by_id: Mapped[str | None] = mapped_column("uploaded_by_id", ForeignKey("users.id", ondelete="SET NULL"))
    uploaded_at: Mapped[datetime] = mapped_column("uploaded_at", DateTime, nullable=False, server_default=func.now())


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    number: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    application_id: Mapped[str] = mapped_column("application_id", ForeignKey("applications.id", ondelete="CASCADE"), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    paid: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    voided: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    refunded_at: Mapped[datetime | None] = mapped_column("refunded_at", DateTime)
    refund_reason: Mapped[str | None] = mapped_column("refund_reason", Text)
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())
    __table_args__ = (
        Index("invoices_one_per_application", "application_id", unique=True),
    )


class PaymentAccount(Base):
    __tablename__ = "payment_accounts"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    display_name: Mapped[str] = mapped_column("display_name", Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    account_holder: Mapped[str | None] = mapped_column("account_holder", Text)
    account_number: Mapped[str | None] = mapped_column("account_number", Text)
    iban: Mapped[str | None] = mapped_column(Text)
    wallet: Mapped[str | None] = mapped_column(Text)
    instructions: Mapped[str | None] = mapped_column(Text)
    checkout_url: Mapped[str | None] = mapped_column("checkout_url", Text)
    currency: Mapped[str] = mapped_column(Text, nullable=False, server_default="PKR")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    seed_key: Mapped[str | None] = mapped_column("seed_key", Text)
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())
    __table_args__ = (
        Index("payment_accounts_seed_key_key", "seed_key", unique=True,
              postgresql_where=text("seed_key is not null")),
    )


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    application_id: Mapped[str] = mapped_column("application_id", ForeignKey("applications.id", ondelete="CASCADE"), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    method: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(PAYMENT_STATUS, nullable=False, server_default="PENDING")
    reference: Mapped[str | None] = mapped_column(Text)
    payment_account_id: Mapped[str | None] = mapped_column("payment_account_id", ForeignKey("payment_accounts.id", ondelete="SET NULL"))
    account_snapshot: Mapped[dict | None] = mapped_column("account_snapshot", JSONB)
    receipt_key: Mapped[str | None] = mapped_column("receipt_key", Text)
    receipt_driver: Mapped[str | None] = mapped_column("receipt_driver", Text)
    receipt_name: Mapped[str | None] = mapped_column("receipt_name", Text)
    receipt_mime: Mapped[str | None] = mapped_column("receipt_mime", Text)
    receipt_size: Mapped[int | None] = mapped_column("receipt_size", Integer)
    reviewed_by_admin_id: Mapped[str | None] = mapped_column("reviewed_by_admin_id", ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column("reviewed_at", DateTime)
    rejection_reason: Mapped[str | None] = mapped_column("rejection_reason", Text)
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())
    __table_args__ = (
        Index("payments_one_pending_per_app", "application_id", unique=True,
              postgresql_where=text("status = 'PENDING'")),
    )


class Consultation(Base):
    __tablename__ = "consultations"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    user_id: Mapped[str | None] = mapped_column("user_id", ForeignKey("users.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    phone: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str | None] = mapped_column(Text)
    topic: Mapped[str | None] = mapped_column(Text)
    preferred_time: Mapped[str | None] = mapped_column("preferred_time", Text)
    message: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(CONSULT_STATUS, nullable=False, server_default="NEW")
    scheduled_at: Mapped[datetime | None] = mapped_column("scheduled_at", DateTime)
    meeting_link: Mapped[str | None] = mapped_column("meeting_link", Text)
    admin_note: Mapped[str | None] = mapped_column("admin_note", Text)
    assigned_to_id: Mapped[str | None] = mapped_column("assigned_to_id", ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())


class ContactMessage(Base):
    __tablename__ = "contact_messages"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    subject: Mapped[str | None] = mapped_column(Text)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    user_id: Mapped[str] = mapped_column("user_id", ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    read: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())


class BlogPost(Base):
    __tablename__ = "blog_posts"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    slug: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    subtitle: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text, nullable=False, server_default="Tax Updates")
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    author: Mapped[str] = mapped_column(Text, nullable=False, server_default="FairTax Tax Desk")
    cover_image: Mapped[str | None] = mapped_column("cover_image", Text)
    tags: Mapped[list | None] = mapped_column(JSONB, server_default="[]")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="PUBLISHED")
    featured: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    reading_minutes: Mapped[int | None] = mapped_column("reading_minutes", Integer)
    seo_title: Mapped[str | None] = mapped_column("seo_title", Text)
    meta_description: Mapped[str | None] = mapped_column("meta_description", Text)
    scheduled_at: Mapped[datetime | None] = mapped_column("scheduled_at", DateTime)
    sort_order: Mapped[int] = mapped_column("sort_order", Integer, nullable=False, server_default="0")
    published_at: Mapped[datetime] = mapped_column("published_at", DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column("updated_at", DateTime, nullable=False, server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column("deleted_at", DateTime)


class TaxYear(Base):
    __tablename__ = "tax_years"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    year: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    published: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    is_default: Mapped[bool] = mapped_column("is_default", Boolean, nullable=False, server_default=text("false"))
    start_date: Mapped[datetime | None] = mapped_column("start_date", DateTime)
    end_date: Mapped[datetime | None] = mapped_column("end_date", DateTime)
    effective_date: Mapped[datetime | None] = mapped_column("effective_date", DateTime)
    legislation_ref: Mapped[str | None] = mapped_column("legislation_ref", Text)
    notes: Mapped[str | None] = mapped_column(Text)
    surcharge_threshold: Mapped[int | None] = mapped_column("surcharge_threshold", Integer)
    surcharge_rate: Mapped[float | None] = mapped_column("surcharge_rate", Float)
    non_salaried_surcharge_threshold: Mapped[int | None] = mapped_column("non_salaried_surcharge_threshold", Integer)
    non_salaried_surcharge_rate: Mapped[float | None] = mapped_column("non_salaried_surcharge_rate", Float)
    company_rate: Mapped[float | None] = mapped_column("company_rate", Float)
    small_company_rate: Mapped[float | None] = mapped_column("small_company_rate", Float)
    banking_rate: Mapped[float | None] = mapped_column("banking_rate", Float)
    min_turnover_rate: Mapped[float | None] = mapped_column("min_turnover_rate", Float)
    slabs: Mapped[list["TaxSlab"]] = relationship("TaxSlab", lazy="selectin", cascade="all, delete-orphan")


class TaxSlab(Base):
    __tablename__ = "tax_slabs"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    tax_year_id: Mapped[str] = mapped_column("tax_year_id", ForeignKey("tax_years.id", ondelete="CASCADE"), nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False, server_default="SALARIED")
    lower_bound: Mapped[int] = mapped_column("lower_bound", Integer, nullable=False)
    rate: Mapped[float] = mapped_column(Float, nullable=False)
    fixed_tax: Mapped[int] = mapped_column("fixed_tax", Integer, nullable=False)
    sort_order: Mapped[int] = mapped_column("sort_order", Integer, nullable=False, server_default="0")


class Entitlement(Base):
    __tablename__ = "entitlements"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    user_id: Mapped[str] = mapped_column("user_id", ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    service_id: Mapped[str] = mapped_column("service_id", ForeignKey("services.id", ondelete="CASCADE"), nullable=False)
    application_id: Mapped[str | None] = mapped_column("application_id", ForeignKey("applications.id", ondelete="SET NULL"))
    payment_id: Mapped[str | None] = mapped_column("payment_id", ForeignKey("payments.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(ENTITLEMENT_STATUS, nullable=False, server_default="PAYMENT_PENDING")
    source: Mapped[str] = mapped_column(ENTITLEMENT_SOURCE, nullable=False, server_default="PAID")
    activated_at: Mapped[datetime | None] = mapped_column("activated_at", DateTime)
    starts_at: Mapped[datetime | None] = mapped_column("starts_at", DateTime)
    expires_at: Mapped[datetime | None] = mapped_column("expires_at", DateTime)
    note: Mapped[str | None] = mapped_column(Text)
    granted_by_admin_id: Mapped[str | None] = mapped_column("granted_by_admin_id", ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column("updated_at", DateTime, nullable=False, server_default=func.now())


class AccessToken(Base):
    __tablename__ = "access_tokens"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    code_hash: Mapped[str] = mapped_column("code_hash", Text, nullable=False, unique=True)
    code_hint: Mapped[str | None] = mapped_column("code_hint", Text)
    type: Mapped[str] = mapped_column(TOKEN_TYPE, nullable=False, server_default="FREE_ACCESS")
    value: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    service_id: Mapped[str | None] = mapped_column("service_id", ForeignKey("services.id", ondelete="CASCADE"))
    access_days: Mapped[int | None] = mapped_column("access_days", Integer)
    max_uses: Mapped[int] = mapped_column("max_uses", Integer, nullable=False, server_default="1")
    uses_count: Mapped[int] = mapped_column("uses_count", Integer, nullable=False, server_default="0")
    max_per_user: Mapped[int] = mapped_column("max_per_user", Integer, nullable=False, server_default="1")
    starts_at: Mapped[datetime | None] = mapped_column("starts_at", DateTime)
    expires_at: Mapped[datetime | None] = mapped_column("expires_at", DateTime)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    campaign: Mapped[str | None] = mapped_column(Text)
    restrict_email: Mapped[str | None] = mapped_column("restrict_email", Text)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by_admin_id: Mapped[str | None] = mapped_column("created_by_admin_id", ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())


class AccessTokenService(Base):
    __tablename__ = "access_token_services"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    token_id: Mapped[str] = mapped_column("token_id", ForeignKey("access_tokens.id", ondelete="CASCADE"), nullable=False)
    service_id: Mapped[str] = mapped_column("service_id", ForeignKey("services.id", ondelete="CASCADE"), nullable=False)


class VerificationCode(Base):
    """One-time codes for email/phone verification (code stored hashed)."""
    __tablename__ = "verification_codes"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    user_id: Mapped[str] = mapped_column("user_id", ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    channel: Mapped[str] = mapped_column(Text, nullable=False, server_default="email")  # email | sms
    code_hash: Mapped[str] = mapped_column("code_hash", Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column("expires_at", DateTime, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    used: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())


class RateLimit(Base):
    """Shared, DB-backed rate-limit counter (a free alternative to Redis).

    One row per limiter key holds the current fixed-window count and when the
    window resets. Increments are atomic via INSERT ... ON CONFLICT, so the
    limit holds across instances and across restarts without Redis. Expired rows
    are swept opportunistically.
    """
    __tablename__ = "rate_limits"
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    reset_at: Mapped[datetime] = mapped_column("reset_at", DateTime(timezone=True), nullable=False)
    __table_args__ = (Index("rate_limits_reset_at_idx", "reset_at"),)


class AuditLog(Base):
    """Append-only record of important administrative actions.

    Captures WHO did WHAT to WHICH entity and WHEN, with optional structured
    detail. Never updated or deleted in normal operation (ADMIN read-only view).
    """
    __tablename__ = "audit_logs"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    actor_id: Mapped[str | None] = mapped_column("actor_id", ForeignKey("users.id", ondelete="SET NULL"))
    actor_email: Mapped[str | None] = mapped_column("actor_email", Text)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str | None] = mapped_column("entity_type", Text)
    entity_id: Mapped[str | None] = mapped_column("entity_id", Text)
    detail: Mapped[dict | None] = mapped_column(JSONB)
    ip: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime, nullable=False, server_default=func.now())
    __table_args__ = (
        Index("audit_logs_created_at_idx", "created_at"),
        Index("audit_logs_entity_idx", "entity_type", "entity_id"),
    )


class TokenRedemption(Base):
    __tablename__ = "token_redemptions"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=create_id)
    token_id: Mapped[str] = mapped_column("token_id", ForeignKey("access_tokens.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[str] = mapped_column("user_id", ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    service_id: Mapped[str | None] = mapped_column("service_id", ForeignKey("services.id", ondelete="SET NULL"))
    entitlement_id: Mapped[str | None] = mapped_column("entitlement_id", ForeignKey("entitlements.id", ondelete="SET NULL"))
    redeemed_at: Mapped[datetime] = mapped_column("redeemed_at", DateTime, nullable=False, server_default=func.now())
