# FairTax Solutions — Python API (FastAPI + PostgreSQL)

A Python port of the FairTax backend. It replaces the Next.js API routes and
server logic with a **FastAPI** application backed by **SQLAlchemy 2.0 +
Alembic** on **PostgreSQL**. The existing Next.js frontend (the bilingual
EN/Urdu UI) is kept and talks to this API over the same `/api/...` paths.

This is the **core backend** delivery: the money-path and foundations are built,
tested, and runnable; the remaining endpoints follow the same patterns and are
listed under *Roadmap*.

## Why this shape

- **FastAPI** — async, typed, Pydantic validation that maps cleanly from the
  original TypeScript.
- **Same auth contract** — HS256 JWT with the exact claims (`userId`, `role`,
  `sessionVersion`), 7-day expiry, and the `fairtax_session` cookie. Set
  `AUTH_SECRET` to the **same value** the frontend uses and the cookie this API
  issues is accepted by the Next.js edge middleware unchanged.
- **Same database shape** — tables, columns (snake_case), native enum types, and
  the partial unique indexes all match the original Drizzle schema, so this can
  own a fresh database the frontend already understands.
- **Faithful domain logic** — the tax engine, pricing resolver, rate limiter,
  ID scheme, and magic-byte file validation are direct ports with matching
  arithmetic and behaviour.

## Project layout

```
app/
  config.py            env + production guards (port of env.ts)
  database.py          SQLAlchemy engine/session/Base
  ids.py               cuid-like id + reference (port of id.ts)
  ratelimit.py         two-pool fail-closed limiter, ip_of, normalize_phone
  storage.py           local-disk / S3 object storage
  filetype.py          magic-byte MIME sniffing
  models.py            all tables (SQLAlchemy)
  schemas.py           Pydantic request/response models
  domain/
    tax.py             compute_tax / compute_business_tax (exact port)
    pricing.py         resolve_price / chargeable_amount
  security/
    passwords.py       bcrypt (cost 10)
    jwt.py             HS256 session tokens (jose-compatible)
    deps.py            get_current_user, role guards, cookie helpers
  services/
    tax_config.py      DB rows -> YearConfig
    entitlements.py    set_entitlement_pending
  routers/
    auth.py  tax.py  services.py  applications.py
    payments.py  admin_payments.py  tokens.py
alembic/               migrations (baseline creates the full schema)
scripts/seed.py        idempotent seed (admin, tax year, services, account)
tests/                 pytest (pure logic: tax, pricing, ratelimit, jwt, ...)
```

## Run it locally

Requires Python 3.11+ and a PostgreSQL database.

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # then set AUTH_SECRET (and DATABASE_URL if needed)

alembic upgrade head            # create the schema
python scripts/seed.py          # seed admin + tax year + services (+ demo if SEED_DEMO=true)
uvicorn app.main:app --reload --port 8000
```

Interactive API docs: http://localhost:8000/docs • Health: `/api/health`

### Or with Docker

```bash
docker compose up --build       # Postgres + API + migrations + seed on :8000
```

## Connect the Next.js frontend

The frontend keeps calling `/api/...`. Point those calls at this API in one of
two ways:

1. **Rewrite/proxy** (simplest): in `next.config.mjs` add a rewrite so
   `/api/:path*` proxies to `http://localhost:8000/api/:path*`. Same-origin from
   the browser's view, so the cookie just works.
2. **Direct cross-origin**: call the API host directly with `credentials:
   "include"` on fetches, and set `CORS_ORIGINS` here to the frontend origin.
   `AUTH_SECRET` must match on both sides.

## Tests

```bash
pip install -r requirements.txt
pytest
```

The suite covers the pure logic (tax arithmetic incl. slabs/surcharge/corporate,
pricing + promos, the two-pool fail-closed rate limiter, bcrypt, JWT round-trip,
ID shape, magic-byte sniffing) and needs **no database**.

## Endpoints in this delivery

| Method | Path | Notes |
|---|---|---|
| POST | `/api/auth/register` | rate-limited, enumeration-safe |
| POST | `/api/auth/login` | throttled by (email,ip) and ip; generic errors |
| POST | `/api/auth/logout` | clears the session cookie |
| GET  | `/api/auth/me` | current user |
| POST | `/api/tax` | public calculator (published years only) |
| GET  | `/api/services` · `/api/services/{slug}` | catalogue + packages |
| POST | `/api/applications` | server-side pricing; **package must belong to service** |
| GET  | `/api/applications` · `/api/applications/{ref}` | mine / by reference (ownership-checked) |
| GET  | `/api/payment-accounts` | signed-in; active receiving accounts (safe fields) |
| POST | `/api/applications/{ref}/pay` | hardened: row lock + re-checks + receipt cleanup |
| POST | `/api/admin/applications/{ref}/verify-payment` | ADMIN; one invoice; marks PAID |
| POST | `/api/admin/applications/{ref}/reject-payment` | ADMIN; serialised with verify |
| POST | `/api/tokens/redeem` | row-locked usage/per-user caps |

## Security notes carried over

- Payment submission locks the application row (`SELECT … FOR UPDATE`) and
  re-checks paid/pending/payable state inside the transaction; the partial
  unique index (`payments_one_pending_per_app`) is the concurrency backstop; an
  uploaded receipt is deleted on every rejected/failed/already-pending path.
- Application pricing is computed on the server and a supplied package must
  belong to the requested service (prevents price manipulation).
- Receipts/documents are validated by magic bytes, never client MIME/extension.
- The rate limiter isolates security-sensitive limits in a fail-closed pool that
  a flood of non-sensitive traffic can never evict.

## Roadmap (same patterns, next phases)

Document upload/download, OTP + email/phone verification, password reset/change
(with `session_version` bump), consultations, support tickets, blog, admin
CRUD (services, packages, tax years/slabs, payment accounts, tokens, users),
refunds, audit log, and the remaining admin dashboards. Each maps 1:1 onto a
router using the models and helpers already here.
