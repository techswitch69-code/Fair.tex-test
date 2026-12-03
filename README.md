# FairTax Solutions — Full Stack

Two projects that run together:

- **`backend-python/`** — the API and business logic: **FastAPI + SQLAlchemy +
  PostgreSQL**. Owns the database, auth, tax engine, applications, payments.
- **`frontend-java/`** — the website: **Spring Boot 3.4 + Thymeleaf + Tailwind**,
  bilingual (English / Urdu, RTL). Renders pages and calls the backend over HTTP.

```
Browser ──HTML──> frontend-java (:3000) ──HTTP + session cookie──> backend-python (:8000) ──> PostgreSQL
```

The browser only talks to the Java app. On login it copies the backend's
`fairtax_session` JWT onto the browser and forwards it to the API on every call;
both services sign with the **same `AUTH_SECRET`**, so one session is valid on
both. Each project has its own README with full detail.

## Prerequisites

- PostgreSQL 16 (or Docker)
- Python 3.11+
- Java 17 and Maven 3.9+ (Spring Boot 3.4 targets Java 17; see `pom.xml`)
- Node 18+ (only to rebuild the Tailwind CSS; a compiled copy is included)

## Quick start

**1. Database** (Docker shown; or use any local Postgres):

```bash
docker run --name fairtax-db -e POSTGRES_PASSWORD=postgres -p 5432:5432 -d postgres:16
```

**2. Backend (API) — `backend-python/`, on port 8000:**

```bash
cd backend-python
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # set AUTH_SECRET (and DATABASE_URL if needed)
alembic upgrade head
python scripts/seed.py          # admin + tax year + services + a receiving account
uvicorn app.main:app --reload --port 8000
```

**3. Frontend (website) — `frontend-java/`, on port 3000:**

```bash
cd frontend-java
npm install && npm run build:css      # CSS is already included; rebuild after template changes
mvn spring-boot:run
```

Open **http://localhost:3000**.

## Shared configuration

| Setting | Backend (`.env`) | Frontend (env var) | Must match? |
|---|---|---|---|
| Auth secret | `AUTH_SECRET` | `AUTH_SECRET` | **Yes** |
| Backend URL | — | `FAIRTAX_API_BASE_URL` (default `http://localhost:8000`) | points at the API |
| Cookie Secure | `AUTH_COOKIE_SECURE` | `FAIRTAX_COOKIE_SECURE` | `true` once on HTTPS |

Use the **same `AUTH_SECRET`** in both, or logins won't carry across.

## Database backup & restore

The database is the source of truth for every customer and admin record. Back it
up with PostgreSQL's own tools (adjust host/user to your deployment):

```bash
# Backup (custom format, compressed)
pg_dump -h <host> -U <user> -d fairtax -Fc -f fairtax-$(date +%F).dump

# Restore into a fresh, empty database
createdb -h <host> -U <user> fairtax_restore
pg_restore -h <host> -U <user> -d fairtax_restore --no-owner fairtax-YYYY-MM-DD.dump
```

Schema changes are managed by Alembic (`alembic upgrade head` / `alembic
downgrade -1`); migrations are reversible — upgrade→downgrade→upgrade round-trips
cleanly. Always test a restore into a **disposable** database, never over
production.

## Notes

- The backend delivery is the **core money-path** (auth, tax, services,
  applications, payments, tokens), tested and verified end-to-end. Remaining
  endpoints are listed in `backend-python/README.md`.
- The frontend covers the **customer journey** (home, services, tax calculator,
  multi-step apply wizard, dashboard, payments) **and** a full admin dashboard
  (applications, services, packages, payment accounts, tax years & slabs,
  consultations).
- This replaces the original Next.js app — you can retire it.
