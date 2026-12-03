# FairTax Solutions — Free Hosting (No Bank Card) — Report & Guide

**Date:** 3 December 2026. Goal: a public HTTPS **client preview** on a genuinely free plan, **no
credit card**, no custom domain, no personal computer kept running. Design and features preserved.

---

## 1. Provider research (checked Dec 2026 — these change often)
| Provider | Card to start? | Free app hosting | Verdict |
|---|---|---|---|
| **Render** | **No** | 1 web service, 512 MB, sleeps when idle; Docker supported | ✅ **chosen (app)** |
| **Neon** | **No** | Serverless Postgres, **persistent**, 0.5 GB | ✅ **chosen (database)** |
| Supabase | No | Postgres 500 MB (alt. to Neon) | ✅ alternative DB |
| Railway | No card, but **$5 trial only** (not perpetual) | — | ❌ runs out |
| Fly.io | **Yes (card)** | — | ❌ |
| Koyeb | **Paid plan required for new users (since Feb 2026)** | — | ❌ |
| Hugging Face Spaces | Docker Spaces **now paid** | — | ❌ |
| Cloudflare / Vercel / Netlify | No | Static / serverless only (no Java/Python server) | ❌ for this app |

**Chosen: Render (app) + Neon (database).** Both require **no bank card**. Render's own free Postgres
expires after ~30–90 days, so we use **Neon** for a database that keeps your data.

## 2. Architecture (one free service)
Render's free plan gives **one** web service, so the two apps run **together in one container**
(`Dockerfile.render`): the FastAPI backend on loopback `127.0.0.1:8000` (never public) and the
Spring Boot frontend on the public `$PORT`. The frontend talks to the backend over loopback
(`FAIRTAX_API_BASE_URL=http://127.0.0.1:8000`). Postgres is external (Neon). **Redis is no longer
required** (see §3). `render.yaml` is a one-click Blueprint for this.

```
Internet ──HTTPS──> Render web service (one container)
                      ├─ Spring Boot frontend  (public $PORT)  ──loopback──┐
                      └─ FastAPI backend        (127.0.0.1:8000) <──────────┘
                                     │
                                     └── Neon PostgreSQL (external, persistent, no card)
```

## 3. What changed for free hosting (code)
**Redis removed as a requirement — replaced by a database-backed rate limiter.** Redis was used
*only* for rate limiting (payment idempotency uses DB row-locking; CSRF uses the Spring session —
neither touched). The limiter now auto-selects its store: **Redis if `REDIS_URL` is set, otherwise
the PostgreSQL database** (a new `rate_limits` table, atomic `INSERT … ON CONFLICT` counters with
window reset and opportunistic cleanup), otherwise in-process. The DB store is shared and survives
restarts, so brute-force protection holds without Redis. Security is preserved: in production a
security-sensitive limit **fails closed** if its store errors (never silently drops to a weaker
store); the app **no longer refuses to start** without Redis. Covered by **6 new tests**
(enforcement, window reset, shared-counter, fail-closed-in-prod, graceful-degrade-in-dev); full
suite **135 passing** against real PostgreSQL. Health (`/api/health`) reports the active backend.

No features were removed. Everything else — auth, customer/admin dashboards, applications, document
upload, bank-transfer payments, JazzCash/Easypaisa code (kept, sandbox-off), invoices, tax
calculator + tax years, blog, contact/consultation, Urdu RTL — is unchanged.

## 4. Known free-tier limitations (honest)
- **Sleeping / cold starts:** a free Render service sleeps after ~15 min idle; the first visit then
  takes ~30–50s to wake. Fine for a preview; not for production.
- **Memory (512 MB):** one container runs both a JVM and Python — tight. The JVM heap is capped
  (`-Xmx256m`) to fit. Keep preview traffic light.
- **Ephemeral file storage:** the free container disk is wiped on every redeploy/restart, so
  **uploaded documents and receipts are temporary** on the free plan. The database (Neon) persists;
  files do not. Migration path for persistence: set `STORAGE_BUCKET` + keys to a free **Cloudflare
  R2** bucket (no egress fees) — the app already supports S3-compatible storage.
- **Not for real payments or real filing:** `PAYMENT_ENV=sandbox`, no live gateway keys, console
  email only. Clearly a preview.

## 5. Deployment — step by step (for a non-technical owner)
You need two free accounts (no card): **Neon** (database) and **Render** (hosting), and a free
**GitHub** account to hold the code.

**A. Put the code on GitHub**
1. Create a free GitHub account and a new **private** repository.
2. Upload this project to it (GitHub's web UI: “Add file → Upload files”, drag the project in,
   “Commit”). The `.gitignore` already keeps secrets out.

**B. Create the database on Neon (no card)**
3. Go to neon.tech → sign up (GitHub login is fine) → **Create project**.
4. Copy the **connection string** it shows (starts with `postgresql://…`). Keep it handy.

**C. Deploy on Render (no card)**
5. Go to render.com → sign up with GitHub (no card) → **New → Blueprint**.
6. Pick your repository. Render reads `render.yaml` and sets up the service.
7. When asked, fill the blanks:
   - **DATABASE_URL** → paste the Neon connection string from step 4.
   - **SEED_ADMIN_PASSWORD** → type a strong password (e.g. `Ftx-Staging-7PnQ2wZk!`) — this is the
     admin login; keep it to share with your client.
   - (AUTH_SECRET is generated automatically.)
8. Click **Apply / Create**. Render builds the image (a few minutes — this is also where the Java
   part compiles) and starts it.
9. When it says **Live**, open the service → copy its URL: `https://<something>.onrender.com`.
   **That is your public preview link** to share with the client. It works on mobile and desktop.
10. Back in the service’s **Environment** tab, set **CORS_ORIGINS** to that same
    `https://<something>.onrender.com` and save (it redeploys).

**D. First check**
11. Open `https://<something>.onrender.com/healthz` → it shows `ok`.
12. Open the main URL (first load is slow if it was asleep), register a customer, and log in as the
    admin (below).

## 6. Environment variables (set on Render)
| Variable | Value |
|---|---|
| `DATABASE_URL` | your Neon connection string |
| `AUTH_SECRET` | auto-generated by Render |
| `NODE_ENV` | `production` |
| `SPRING_PROFILES_ACTIVE` | `prod` |
| `FAIRTAX_COOKIE_SECURE` | `true` |
| `ALLOW_EPHEMERAL_STORAGE` | `true` (free disk is ephemeral) |
| `PAYMENT_ENV` | `sandbox` |
| `FAIRTAX_API_BASE_URL` | `http://127.0.0.1:8000` |
| `SEED_ON_START` | `true` |
| `SEED_STAGING_DEMO` | `true` (fills the admin dashboard with test data) |
| `SEED_ADMIN_EMAIL` | `admin@staging.fairtax.pk` |
| `SEED_ADMIN_PASSWORD` | your strong password |
| `CORS_ORIGINS` | your `https://<app>.onrender.com` |
| `REDIS_URL` / `RATE_LIMIT_STORE` | leave unset (uses the database) |

## 7. Logins (staging — share securely, rotate after)
- **Admin (full dashboard):** `admin@staging.fairtax.pk` / *(the SEED_ADMIN_PASSWORD you set)*.
  Full access: applications, payment verify/reject, invoices, services, packages, tax years,
  payment accounts, contact inbox, consultations, audit log. Mobile = hamburger menu.
- **Demo customer:** `customer@demo.test` / `Demo@12345` (from `SEED_STAGING_DEMO`); clients can also
  self-register. The staging seed also adds sample applications, a **pending payment to verify**, a
  consultation and a contact message, and an **active TEST bank account** — so the admin can test
  everything immediately. No real customer data is used.

## 8. Testing performed (here, honestly)
- Backend: **135 tests pass** against real PostgreSQL (+ Redis where set) — auth, authorization,
  customer isolation, CSRF (backend side), payments incl. tampered-callback rejection, file upload,
  audit, tax + boundaries, migrations, **and the 6 new DB-rate-limiter tests**.
- Verified the app **starts in production with no Redis** (DB limiter, `/api/health` →
  `rateLimit.backend: db`), and the all-in-one start script + `render.yaml` + `Dockerfile.render`
  are syntactically valid and the backend half runs.
- **Not run here:** the Java compile and the combined container runtime (this sandbox blocks Maven
  Central). **Render’s build runs the Maven compile** — that’s where it’s verified. Browser-based
  responsive testing must be done on the live URL (checklist in `MOBILE-TESTING-REPORT.md`). If the
  Render build logs show anything, send them and I’ll fix it.

## 9. Production upgrade path
When you go live: move off the free tier (paid Render/Railway or a VPS so it doesn’t sleep), keep
Neon (or a managed Postgres) with **backups**, set **Cloudflare R2** (or S3) for persistent
documents, add real SMTP, add real JazzCash/Easypaisa merchant credentials (sandbox-verify first),
turn **off** `SEED_ON_START`/`SEED_STAGING_DEMO`, and follow `DEPLOYMENT.md`’s production checklist.
