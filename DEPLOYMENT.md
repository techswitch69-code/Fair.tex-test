# FairTax Solutions — Deployment Guide

## 1. Recommended architecture

FairTax is three long-running pieces plus storage:

| Piece | What it is | Runs as |
|---|---|---|
| **frontend** | Spring Boot + Thymeleaf website (port 3000) | container |
| **backend** | FastAPI API + business logic (port 8000) | container |
| **db** | PostgreSQL 16 — source of truth | managed database |
| **storage** | customer documents / receipts | S3-compatible object storage |

Both app containers are stateless (sessions are JWT cookies), so they scale
horizontally. Two sensible hosting arrangements:

- **Simplest (single VPS):** one Linux VM running `docker compose up`, with a
  reverse proxy (Caddy or nginx) terminating HTTPS in front of the frontend.
  Good for launch and low/medium traffic. PostgreSQL can run as the compose
  `db` service with a backed-up volume, or as a managed DB.
- **Managed/scalable:** a container platform (Render, Railway, Fly.io, AWS ECS/
  Fargate, Google Cloud Run) running the two images, a **managed PostgreSQL**
  (RDS / Cloud SQL / Neon / Supabase), and **S3-compatible object storage**
  (AWS S3, Cloudflare R2, Backblaze B2) for documents. Add **Redis** (ElastiCache
  / Upstash) only when you run more than one backend instance.

No provider is hardcoded. Start on the VPS arrangement; move the database and
storage to managed services as you grow — the only change is environment
variables.

## 2. Required services
- A container host (VM with Docker, or a managed container platform).
- PostgreSQL 16.
- S3-compatible object storage (for production document persistence).
- Optional: Redis (multi-instance rate limiting), an SMTP provider (email).
- A domain + DNS, and TLS certificates (Let's Encrypt via the reverse proxy).

## 3. Domain & DNS
Point an `A`/`AAAA` record for your domain at the host's IP. If the frontend and
backend share a host, the browser only needs the frontend's domain; the frontend
reaches the backend internally over `FAIRTAX_API_BASE_URL`. Expose the backend
publicly only if you need the API cross-origin.

## 4. Environment variables
Copy `.env.docker.example` to `.env` and fill it in. Key production values:

- `AUTH_SECRET` — 32+ char random string (`openssl rand -base64 48`). Backend-only.
- `POSTGRES_*` / `DATABASE_URL` — database credentials.
- `NODE_ENV=production`, `SPRING_PROFILES_ACTIVE=prod` — turns on prod guards and
  secure cookies, disables Thymeleaf caching off, hides stack traces.
- `FAIRTAX_COOKIE_SECURE=true` — once served over HTTPS.
- `SITE_URL` / `CORS_ORIGINS` — your real domain (restricts CORS).
- `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD` — a real admin (12+ chars); never a
  default password. `.example` addresses are rejected in production.
- Object storage: `STORAGE_BUCKET`, `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY`,
  `STORAGE_ENDPOINT`, `STORAGE_REGION` (set these instead of
  `ALLOW_EPHEMERAL_STORAGE`).
- `SMTP_*` — email provider. `REDIS_URL` — only for multiple instances.
- `CONTACT_EMAIL_TO` — mailbox that receives public "Contact us" messages
  (falls back to `SMTP_FROM`). Backend.
- `FAIRTAX_CONTACT_EMAIL` / `FAIRTAX_CONTACT_PHONE` — public contact details shown
  on the Contact page. Blank hides the field (no placeholder is ever shown).
- `FAIRTAX_WHATSAPP` — WhatsApp number (digits only); blank hides the buttons.
- `FAIRTAX_LIVECHAT` — optional live-chat widget script URL; blank = no widget.

Never commit `.env` or real secrets. Use your platform's secret manager. A
root `.gitignore` already excludes `.env` and build artifacts.

## 5. PostgreSQL setup
Managed DB: create a database, copy its connection string into `DATABASE_URL`
(scheme `postgresql+psycopg://…`). The backend container runs
`alembic upgrade head` on start (see `docker-entrypoint.sh`), so the schema is
created/updated automatically. SQLAlchemy pools connections per process; size it
with your instance count. **Never** point production at a disposable/in-memory DB.

## 6. Object storage (documents)
Local disk does **not** persist on most cloud hosts and isn't shared across
instances. For production set `STORAGE_BUCKET` (+ keys/endpoint/region) so
receipts and documents go to S3-compatible storage. Documents are private: they
are served only through the authenticated, ownership-checked download endpoint —
never from a public URL or a web-root directory.

## 7. Build & deploy
There are two Compose configurations:

- **Development** (base file) — one command, no `.env` needed, seeds demo data,
  HTTP cookies, local file storage, throwaway secret:
  ```bash
  docker compose up --build
  ```
- **Production** (base + override) — requires real secrets and REFUSES to start
  without them; forces `NODE_ENV=production`, secure cookies, durable S3 storage,
  restricted CORS and no automatic seeding:
  ```bash
  cp .env.docker.example .env      # fill in real secrets
  docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
  docker compose ps                # check health
  docker compose logs -f backend   # watch migrations on first boot
  ```
  Run the baseline data seed ONCE, deliberately, after the first deploy:
  ```bash
  docker compose -f docker-compose.yml -f docker-compose.prod.yml \
    run --rm -e SEED_ON_START=true backend python scripts/seed.py
  ```
On a managed platform, build the two images from `backend-python/Dockerfile`
and `frontend-java/Dockerfile` and set the env vars there instead of `.env`.
Never ship the development configuration to production.

## 8. Database migrations
Migrations are Alembic and run automatically on backend start. To run manually:
```bash
docker compose exec backend alembic upgrade head     # apply
docker compose exec backend alembic downgrade -1     # roll back one
docker compose exec backend alembic current          # show version
```
Migrations are reversible (upgrade → downgrade → upgrade round-trips cleanly).

## 9. HTTPS
Put a reverse proxy in front of the frontend and let it terminate TLS. Example
with Caddy (automatic Let's Encrypt):
```
yourdomain.com {
    reverse_proxy localhost:3000
}
```
Then set `FAIRTAX_COOKIE_SECURE=true` and `SITE_URL=https://yourdomain.com`.

## 10. SMTP
Set `SMTP_HOST/PORT/USER/PASSWORD/FROM/SECURITY` to your provider (SES, SendGrid,
Mailgun, or your domain's SMTP). With it set, OTP codes and password-reset links
are emailed; left blank, they are logged (dev only) and never exposed in prod.

## 11. Payment gateway
Payments are currently **manual bank-transfer with admin verification** — the app
never marks a payment paid until an admin approves the uploaded receipt, and it
never fabricates a gateway confirmation. To add an online gateway, integrate the
provider's **official server-side verification** (verify the transaction on the
backend before setting status), and keep credentials in env vars only.

## 12. Health-check verification
- Backend: `GET /api/health` → `200` (also the container `HEALTHCHECK`).
- Frontend: `GET /` → `200` once the backend is reachable.
```bash
curl -fsS http://localhost:8000/api/health && echo OK
```

## 13. Backup & recovery
```bash
# Backup (custom format)
docker compose exec db pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB" > fairtax-$(date +%F).dump
# Restore into a fresh database
docker compose exec -T db pg_restore -U "$POSTGRES_USER" -d fairtax_restore --no-owner < fairtax-YYYY-MM-DD.dump
```
Also back up the object-storage bucket. Test restores into a **disposable** DB —
never over production. The `db-data` and `backend-storage` volumes hold state;
don't delete them on deploy.

## 14. Rollback
App: redeploy the previous image tag (the images are stateless). Schema: if a
release added a migration, `alembic downgrade -1` reverses it. Always snapshot
the database (section 13) before a release so you can restore if needed.

## 15. Post-deployment security checklist
- [ ] `NODE_ENV=production` and `SPRING_PROFILES_ACTIVE=prod` are set.
- [ ] `AUTH_SECRET` is a strong unique secret; no default/demo passwords.
- [ ] HTTPS enforced; `FAIRTAX_COOKIE_SECURE=true`; cookies are HttpOnly + SameSite=Lax.
- [ ] `CORS_ORIGINS` restricted to your domain.
- [ ] `REDIS_URL` set and reachable — in production the backend **fails to start**
      if Redis is unavailable, and security-sensitive rate limits **fail closed**
      rather than silently using the per-process store. `/api/health` reports Redis.
- [ ] Object storage configured; documents not in any public directory.
- [ ] `/api/health` green (`redis.reachable: true`); stack traces not exposed.
- [ ] Database backups scheduled and a restore tested.
- [ ] `.env` / secrets not committed; managed via the platform's secret store.
- [ ] Admin account uses a real email + strong password.

---
Do not point this at a live production database or deploy to production without
your own review and explicit go-ahead. This guide prepares the deployment; it
does not perform it.
