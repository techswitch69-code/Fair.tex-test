"""FastAPI application entrypoint.

Wires the routers, enables CORS for the Next.js frontend (credentials/cookies
allowed), and validates the environment once at startup so misconfiguration
fails fast rather than surfacing as a confusing runtime error later.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from .config import settings
from .ratelimit import rate_limit_health, verify_rate_limit_backend_at_startup
from .routers import (
    admin, admin_payments, admin_tokens, applications, auth, consultations, contacts,
    documents, oauth, online_payments, payment_accounts, payments, services, tax, tokens,
)

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate_runtime()
    # Verify the active rate-limit backend (fail fast in prod if Redis was chosen
    # but is unreachable; the DB backend needs no separate check).
    verify_rate_limit_backend_at_startup()
    yield


app = FastAPI(title=f"{settings.app_name} API", version="1.0.0", lifespan=lifespan)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Adds baseline security headers to every API response. HSTS is only sent
    in production (behind HTTPS) so it never breaks local http:// development."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        if settings.is_production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response


app.add_middleware(SecurityHeadersMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,  # required so the session cookie is sent/accepted
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (auth, oauth, tax, services, applications, payments, online_payments, payment_accounts,
          admin_payments, admin, admin_tokens, tokens, consultations, contacts, documents):
    app.include_router(r.router)


@app.get("/api/health", tags=["health"])
def health():
    rl = rate_limit_health()
    # Degraded only if the active backend is configured-and-unreachable.
    ok = rl.get("reachable") is not False
    return {"ok": ok, "service": settings.app_name, "rateLimit": rl}
