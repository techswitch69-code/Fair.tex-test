# FairTax Solutions — Railway Client-Preview Deployment (Staging)

A temporary, public **HTTPS** staging environment on **Railway** — no custom domain, no personal
computer kept running. Everything runs on Railway-managed infrastructure.

> **Who runs the deploy:** these steps run on **your** Railway account (I can't provision your
> account or open the generated URL from this environment). Follow them once and you'll have a public
> preview URL. If a build/health step fails, paste me the Railway deploy logs and I'll fix it.

---

## Architecture (5 pieces, all on Railway)
| Piece | What | Public? |
|---|---|---|
| **frontend** | Spring Boot (Dockerfile) — the website | ✅ public HTTPS domain |
| **backend** | FastAPI (Dockerfile) — the API | ❌ private only |
| **Postgres** | Railway managed PostgreSQL | ❌ private |
| **Redis** | Railway managed Redis | ❌ private |
| **Volume** | Railway persistent volume on the backend at `/app/.storage` for documents/receipts | ❌ |

The frontend reaches the backend over Railway's **private network**
(`http://backend.railway.internal:8000`); only the frontend is exposed to the internet.

Config already added to the repo: `frontend-java/railway.json`, `backend-python/railway.json`,
`$PORT` binding (frontend), dual-stack `::` binding (backend, for Railway's IPv6 private net),
a `/healthz` liveness endpoint (frontend) and `/api/health` (backend, now also reports Redis).

---

## Step-by-step

### 0. Push the repo to GitHub (no secrets)
`.gitignore` already excludes `.env`. Push the project to a GitHub repo. Railway deploys from it.

### 1. New Railway project
Railway → **New Project** → **Deploy from GitHub repo** → pick the repo.

### 2. Add managed data stores
In the project: **+ New → Database → Add PostgreSQL**, then again **→ Add Redis**.
(These are private by default — never expose them publicly.)

### 3. Backend service
- **+ New → GitHub Repo** (same repo) → in the service **Settings → Root Directory** set
  `backend-python`. Railway detects the Dockerfile and `railway.json`.
- **Variables** (Settings → Variables) — paste these (see the table below for the full list):
  - `DATABASE_URL` = `${{Postgres.DATABASE_URL}}`  ← Railway reference variable
  - `REDIS_URL` = `${{Redis.REDIS_URL}}`
  - `PORT` = `8000`  (deterministic internal port)
  - `NODE_ENV` = `production`
  - `AUTH_SECRET` = *(generate: `openssl rand -base64 36`)*
  - `SEED_ON_START` = `true`   (creates fictional data + the test admin, once)
  - `SEED_ADMIN_EMAIL` = `admin@staging.fairtax.pk`
  - `SEED_ADMIN_PASSWORD` = *(see “Test admin” below)*
  - `SEED_STAGING_DEMO` = `true`   (populates the admin dashboard with fictional
    applications, a pending payment to verify, a consultation and a contact message
    — so the client can test everything immediately; staging only)
  - `ALLOW_EPHEMERAL_STORAGE` = `true`   (durable in practice via the volume in step 3b)
  - `STORAGE_DIR` = `/app/.storage`
  - `PAYMENT_ENV` = `sandbox`
  - (leave `SMTP_*`, `JAZZCASH_*`, `EASYPAISA_*`, `OAUTH_*` **blank** — email logs to console,
    online gateways stay disabled; manual bank transfer still works)
- **3b. Volume:** service **Settings → Volumes → New Volume**, mount path `/app/.storage`.
- `CORS_ORIGINS` / `NEXT_PUBLIC_SITE_URL`: set after step 5 (once the public URL exists).

### 4. Deploy the backend & let migrations run
Deploy. The entrypoint runs `alembic upgrade head` then seeds (idempotent). Watch the logs for
`Redis connectivity verified at startup` and `Seed complete.`

### 5. Frontend service
- **+ New → GitHub Repo** → **Root Directory** = `frontend-java`.
- **Variables:**
  - `SPRING_PROFILES_ACTIVE` = `prod`   (secure cookies + template caching)
  - `FAIRTAX_COOKIE_SECURE` = `true`
  - `FAIRTAX_API_BASE_URL` = `http://backend.railway.internal:8000`
    *(must match the backend service name; rename the backend service to `backend` if needed)*
  - do **not** set `PORT` — Railway provides it and Spring binds `${PORT}`.
- **Settings → Networking → Generate Domain** → you get `https://<something>.up.railway.app`.
  That is your public preview URL. It works on mobile and desktop with no custom domain.

### 6. Close the loop (CORS + site URL)
Back on the **backend** service set:
- `CORS_ORIGINS` = `https://<your-frontend-domain>.up.railway.app`
- `NEXT_PUBLIC_SITE_URL` = same
Redeploy the backend (Railway does this automatically on variable change).

### 7. Verify (do this before telling the client)
- Frontend: open `https://<domain>/healthz` → `ok`.
- Backend health (Railway shell on the backend, or temporarily expose): `/api/health` →
  `{"ok":true,...,"redis":{"reachable":true}}`.
- Open the public URL and walk the journey: register → login → apply → upload a document →
  (admin) activate a fictional bank account → pay by bank transfer + receipt → admin verify →
  invoice download. Switch to Urdu with the language toggle (RTL).

---

## Environment variables

### Backend (private)
| Variable | Staging value |
|---|---|
| `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` |
| `REDIS_URL` | `${{Redis.REDIS_URL}}` |
| `PORT` | `8000` |
| `NODE_ENV` | `production` |
| `AUTH_SECRET` | 36+ random chars (`openssl rand -base64 36`) |
| `SEED_ON_START` | `true` |
| `SEED_ADMIN_EMAIL` | `admin@staging.fairtax.pk` |
| `SEED_ADMIN_PASSWORD` | strong random (see below) |
| `SEED_STAGING_DEMO` | `true` (populate the admin dashboard for testing — staging only) |
| `ALLOW_EPHEMERAL_STORAGE` | `true` (durable via volume) |
| `STORAGE_DIR` | `/app/.storage` |
| `PAYMENT_ENV` | `sandbox` |
| `CORS_ORIGINS` | the frontend public URL |
| `NEXT_PUBLIC_SITE_URL` | the frontend public URL |

### Frontend (public)
| Variable | Staging value |
|---|---|
| `SPRING_PROFILES_ACTIVE` | `prod` |
| `FAIRTAX_COOKIE_SECURE` | `true` |
| `FAIRTAX_API_BASE_URL` | `http://backend.railway.internal:8000` |
| `FAIRTAX_CONTACT_EMAIL` / `FAIRTAX_CONTACT_PHONE` / `FAIRTAX_WHATSAPP` | optional |

For true S3 instead of the volume, set `STORAGE_BUCKET` + `STORAGE_ACCESS_KEY` +
`STORAGE_SECRET_KEY` (+ `STORAGE_ENDPOINT`/`STORAGE_REGION`) — e.g. a free Cloudflare R2 bucket — and
drop `ALLOW_EPHEMERAL_STORAGE`.

---

## Test logins (staging — share securely, rotate after the preview)
- **Admin (full access):** `admin@staging.fairtax.pk` / `Ftx-Staging-7PnQ2wZk!` *(throwaway staging
  password — set it as `SEED_ADMIN_PASSWORD`; regenerate anytime with `openssl rand -base64 18`).*
  This account has the **complete admin dashboard**: overview/analytics, applications + status
  updates, document review, **payment verify/reject**, invoices, services, packages, tax-year
  management, payment accounts, access keys, consultations, **contact inbox**, and the **audit log**.
  On mobile, the admin nav is the hamburger menu (top-left).
- **Demo customer:** `customer@demo.test` / `Demo@12345` (created by `SEED_STAGING_DEMO`). The client
  can also self-register new customers. **No real customer data is ever copied into staging.**

### What the client can test immediately (seeded, fictional)
With `SEED_STAGING_DEMO=true` the admin dashboard opens already populated:
- **3 sample applications** — one *Submitted*, one *Payment-pending* (with a **pending bank-transfer
  payment the admin can Verify or Reject** → issues an invoice, flips status to Processing), one
  *Processing*.
- **1 consultation** in the Consultations inbox and **1 message** in the Contact inbox.
- An **active fictional bank account** so the manual-payment flow works end-to-end.
Verified here: admin login → Verify payment → pending-payments 1→0, revenue updates, status →
Processing, action written to the **audit log**.

> The default (non-demo) seeded bank account is intentionally **inactive** so production never shows
> dummy details; `SEED_STAGING_DEMO` adds a clearly-labelled TEST account for staging only.

---

## Security (staging)
- No `.env` in the repo; all secrets are Railway variables.
- Postgres and Redis are private Railway services — never given a public domain.
- Only the **frontend** is public; the backend is reachable only on the private network.
- `NODE_ENV=production` enforces a strong `AUTH_SECRET` and requires Redis at startup; cookies are
  Secure + HttpOnly + SameSite=Lax over Railway HTTPS; CSRF protection is on.
- `PAYMENT_ENV=sandbox` with blank gateway keys → **no live JazzCash/Easypaisa charges**.
- Email is console-only unless you set `SMTP_*`.
- This is a **temporary client preview, not production** — don't enable live payments, live tax
  filing, or real email until the production launch checklist (`DEPLOYMENT.md`) is done.

## Redeployment & reliability
- `restartPolicyType: ON_FAILURE` (max 10) on both services (in `railway.json`).
- Migrations run on every boot (idempotent); the volume keeps documents across redeploys; managed
  Postgres/Redis persist independently. Sessions persist (JWT cookie + server CSRF session).
- Health checks: frontend `/healthz`, backend `/api/health` (300s start window).
