"""Centralised environment configuration.

Mirrors the original Next.js `src/lib/env.ts`: one place to resolve the auth
secret and validate required production variables, so the API fails fast on a
missing/weak secret rather than starting in an insecure state.
"""
from __future__ import annotations

import sys
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Shared, non-secret constant. MUST match the frontend's SESSION_COOKIE so the
# existing Next.js middleware can verify the token this backend issues.
SESSION_COOKIE = "fairtax_session"

# Used only in development/test. In production a missing/weak secret aborts
# startup (see `validate()`), so this fallback is never reachable there.
_DEV_FALLBACK_SECRET = "dev-only-insecure-secret-change-me-0123456789abcdef"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    # Core
    node_env: str = Field(default="development", alias="NODE_ENV")
    database_url: str = Field(default="postgresql://postgres:postgres@127.0.0.1:5432/postgres", alias="DATABASE_URL")
    auth_secret: str | None = Field(default=None, alias="AUTH_SECRET")
    db_pool_size: int = Field(default=5, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=10, alias="DB_MAX_OVERFLOW")

    # App / branding
    app_name: str = Field(default="FairTax Solutions", alias="NEXT_PUBLIC_APP_NAME")
    site_url: str = Field(default="http://localhost:3000", alias="NEXT_PUBLIC_SITE_URL")
    auth_cookie_secure: str | None = Field(default=None, alias="AUTH_COOKIE_SECURE")

    # CORS: comma-separated list of allowed origins for the browser frontend.
    cors_origins: str = Field(default="http://localhost:3000", alias="CORS_ORIGINS")

    # OTP
    otp_secret: str | None = Field(default=None, alias="OTP_SECRET")
    otp_ttl_minutes: int = Field(default=10, alias="OTP_TTL_MINUTES")

    # Rate limiting
    trusted_proxy_hops: int = Field(default=1, alias="TRUSTED_PROXY_HOPS")
    # Optional shared store for multi-instance deployments. When set, rate limits
    # are enforced in Redis so they hold across all app instances; unset => the
    # in-process store (correct for a single instance).
    redis_url: str | None = Field(default=None, alias="REDIS_URL")
    # Rate-limit store: "redis" | "db" | "memory". Default (unset) auto-selects:
    # redis if REDIS_URL, else the database (shared, survives restarts — the free
    # no-Redis option), else in-process. Security-sensitive limits never silently
    # drop to in-process in production.
    rate_limit_store: str | None = Field(default=None, alias="RATE_LIMIT_STORE")

    # Storage
    storage_dir: str = Field(default=".storage", alias="STORAGE_DIR")
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, alias="MAX_UPLOAD_BYTES")
    storage_bucket: str | None = Field(default=None, alias="STORAGE_BUCKET")
    storage_region: str = Field(default="us-east-1", alias="STORAGE_REGION")
    storage_endpoint: str | None = Field(default=None, alias="STORAGE_ENDPOINT")
    storage_access_key: str | None = Field(default=None, alias="STORAGE_ACCESS_KEY")
    storage_secret_key: str | None = Field(default=None, alias="STORAGE_SECRET_KEY")
    allow_ephemeral_storage: str = Field(default="false", alias="ALLOW_EPHEMERAL_STORAGE")

    # Seed / bootstrap admin
    seed_admin_email: str | None = Field(default=None, alias="SEED_ADMIN_EMAIL")
    seed_admin_password: str | None = Field(default=None, alias="SEED_ADMIN_PASSWORD")
    seed_demo: str = Field(default="false", alias="SEED_DEMO")
    # Opt-in: populate a STAGING preview with fictional applications, a pending
    # payment, a consultation and a contact message so the admin dashboard is
    # testable out of the box. Runs even in production-mode staging (explicit
    # flag), but is OFF by default — never enable on a real production launch.
    seed_staging_demo: str = Field(default="false", alias="SEED_STAGING_DEMO")

    # ---- Email (SMTP) delivery -------------------------------------------
    smtp_host: str | None = Field(default=None, alias="SMTP_HOST")
    smtp_port: int = Field(default=587, alias="SMTP_PORT")
    smtp_user: str | None = Field(default=None, alias="SMTP_USER")
    smtp_password: str | None = Field(default=None, alias="SMTP_PASSWORD")
    smtp_from: str | None = Field(default=None, alias="SMTP_FROM")
    smtp_security: str = Field(default="starttls", alias="SMTP_SECURITY")  # starttls | ssl | none
    smtp_timeout: int = Field(default=15, alias="SMTP_TIMEOUT")
    # Where public "Contact us" messages are emailed. Falls back to the SMTP
    # from/mailbox address when unset so the destination is never the visitor's
    # own (sender) address.
    contact_email_to: str | None = Field(default=None, alias="CONTACT_EMAIL_TO")

    # ---- SMS delivery (optional) -----------------------------------------
    sms_provider: str | None = Field(default=None, alias="SMS_PROVIDER")  # e.g. twilio
    sms_from: str | None = Field(default=None, alias="SMS_FROM")
    sms_account_sid: str | None = Field(default=None, alias="SMS_ACCOUNT_SID")
    sms_auth_token: str | None = Field(default=None, alias="SMS_AUTH_TOKEN")

    # ---- Online payment gateways (Pakistan) ------------------------------
    # All blank by default -> the provider is simply disabled. Fill these from
    # your merchant portal. IMPORTANT: confirm the exact hash formula and
    # endpoints against your provider's CURRENT integration guide and test in
    # sandbox before going live.
    payment_env: str = Field(default="sandbox", alias="PAYMENT_ENV")  # sandbox | live
    # JazzCash (hosted checkout: card + JazzCash wallet + OTC on one page)
    jazzcash_merchant_id: str | None = Field(default=None, alias="JAZZCASH_MERCHANT_ID")
    jazzcash_password: str | None = Field(default=None, alias="JAZZCASH_PASSWORD")
    jazzcash_integrity_salt: str | None = Field(default=None, alias="JAZZCASH_INTEGRITY_SALT")
    # Easypaisa / Easypay (hosted checkout: mobile account + card + OTC)
    easypaisa_store_id: str | None = Field(default=None, alias="EASYPAISA_STORE_ID")
    easypaisa_hash_key: str | None = Field(default=None, alias="EASYPAISA_HASH_KEY")

    # ---- Social login (OAuth) --------------------------------------------
    # Blank = provider disabled. Create the OAuth apps in Google Cloud Console /
    # Meta for Developers and set the authorized redirect URI to
    # <SITE_URL>/oauth/<provider>/callback.
    oauth_google_client_id: str | None = Field(default=None, alias="OAUTH_GOOGLE_CLIENT_ID")
    oauth_google_client_secret: str | None = Field(default=None, alias="OAUTH_GOOGLE_CLIENT_SECRET")
    oauth_facebook_client_id: str | None = Field(default=None, alias="OAUTH_FACEBOOK_CLIENT_ID")
    oauth_facebook_client_secret: str | None = Field(default=None, alias="OAUTH_FACEBOOK_CLIENT_SECRET")

    # ---- derived helpers -------------------------------------------------
    @property
    def is_production(self) -> bool:
        return self.node_env == "production"

    @property
    def rate_limit_backend(self) -> str:
        """Resolve the active rate-limit store: redis | db | memory."""
        override = (self.rate_limit_store or "").strip().lower()
        if override in ("redis", "db", "memory"):
            return override
        if self.redis_url:
            return "redis"
        if self.database_url:
            return "db"
        return "memory"

    @property
    def redis_required(self) -> bool:
        """True only when Redis is the chosen backend in production — then it must
        be reachable at startup. Without Redis, the DB-backed store is used (a
        shared store that survives restarts), so Redis is not required."""
        return self.is_production and self.rate_limit_backend == "redis"

    @property
    def auth_secret_value(self) -> str:
        raw = self.auth_secret
        if self.is_production and (not raw or len(raw) < 32):
            raise RuntimeError(
                "AUTH_SECRET must be set to a strong value (32+ chars) in production. "
                "Refusing to start with a missing or weak secret."
            )
        return raw if raw else _DEV_FALLBACK_SECRET

    @property
    def auth_secret_bytes(self) -> bytes:
        return self.auth_secret_value.encode("utf-8")

    @property
    def otp_secret_value(self) -> str:
        if self.otp_secret:
            return self.otp_secret
        # Domain-separated derivation from the auth secret, matching env.ts.
        return f"otp-hmac:{self.auth_secret_value}"

    @property
    def cookie_secure(self) -> bool:
        if self.auth_cookie_secure is not None:
            return self.auth_cookie_secure == "true"
        return self.site_url.startswith("https://")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def mail_configured(self) -> bool:
        return bool(self.smtp_host)

    @property
    def mail_from(self) -> str:
        return self.smtp_from or self.smtp_user or "no-reply@fairtax.local"

    @property
    def contact_recipient(self) -> str:
        """Destination mailbox for contact-form messages (never the sender)."""
        return self.contact_email_to or self.mail_from

    @property
    def sms_configured(self) -> bool:
        return bool(self.sms_provider and self.sms_account_sid and self.sms_auth_token and self.sms_from)

    def validate_runtime(self) -> None:
        """Validate required production variables. Called once at startup."""
        errors: list[str] = []
        if not self.database_url:
            errors.append("DATABASE_URL is required.")
        if self.is_production and (not self.auth_secret or len(self.auth_secret) < 32):
            errors.append("AUTH_SECRET (32+ chars) is required in production.")

        has_bucket = bool(self.storage_bucket)
        has_access = bool(self.storage_access_key)
        has_secret = bool(self.storage_secret_key)
        if self.is_production and not has_bucket and self.allow_ephemeral_storage != "true":
            errors.append(
                "Durable file storage is not configured. Set STORAGE_BUCKET (+ credentials) "
                "for S3-compatible object storage, or ALLOW_EPHEMERAL_STORAGE=true to knowingly "
                "use non-durable local disk."
            )
        if self.is_production and has_bucket and (not has_access or not has_secret):
            missing = "STORAGE_ACCESS_KEY" if not has_access else "STORAGE_SECRET_KEY"
            errors.append(f"Object storage is partially configured: STORAGE_BUCKET is set but {missing} is missing.")
        if not has_bucket and (has_access != has_secret):
            errors.append("Incomplete storage credentials: set STORAGE_ACCESS_KEY and STORAGE_SECRET_KEY together.")

        if errors:
            raise RuntimeError("Invalid configuration (see .env.example):\n  - " + "\n  - ".join(errors))


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
