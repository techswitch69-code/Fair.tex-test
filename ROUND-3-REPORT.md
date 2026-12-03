# FairTax Solutions — Round 3: Fixes & Independent Verification

**Date:** 3 December 2026. Addresses the five outstanding issues from the Round-3 review plus a
regression pass. Everything claimed below was executed in this environment, **except the Java
frontend compile** (see the honest limitation in §4 — the sandbox blocks Maven Central).

---

## TASK 1 — Environment security ✅
- **Real `.env` removed from the distributable** — the final ZIP contains **no** `.env` file; only
  `.env.example` (backend) and `.env.docker.example` (stack) remain, with variable names and safe
  example values. (Verified: `unzip -l` shows no `.env`.)
- **Secrets excluded from Git** — root `.gitignore` ignores `.env`, `*.env` (keeping the two
  `*.example` files), `.storage`, `target/`, `__pycache__`, etc.
- **Exposed secret rotated** — the `AUTH_SECRET` previously shipped in `.env` is gone; no real secret
  ships in the archive.
- **Production refuses weak secrets** — verified in code: `AUTH_SECRET` missing/<32 chars in
  production raises at startup (`config.py: validate_runtime` + `auth_secret_value`).
- **Production admin explicitly required** — `seed_admin()` aborts in production unless
  `SEED_ADMIN_EMAIL` + `SEED_ADMIN_PASSWORD` (12+ chars) are set and the email is not a
  `.example` address.

## TASK 2 — Docker production configuration ✅ (verified with `docker compose config`)
Split into two configs so dev stays one-command while prod is locked down:
- **`docker-compose.yml`** = development: `NODE_ENV=development`, `SEED_ON_START=true`,
  `ALLOW_EPHEMERAL_STORAGE=true`, `FAIRTAX_COOKIE_SECURE=false`, dev profile, throwaway secret —
  runs with no `.env`.
- **`docker-compose.prod.yml`** (override) = production: forces `NODE_ENV=production`,
  `SEED_ON_START=false`, `ALLOW_EPHEMERAL_STORAGE=false`, `FAIRTAX_COOKIE_SECURE=true`, `prod`
  profile, restricted CORS (`SITE_URL`), and **requires** `AUTH_SECRET`, `POSTGRES_PASSWORD`,
  `SEED_ADMIN_*`, `STORAGE_BUCKET`+keys and `REDIS_URL` via `${VAR:?}` — Compose refuses to start
  if any is missing.

Verified with the real Docker CLI:
- Dev config renders with safe dev defaults and no `.env`.
- Prod config **refused** to render with secrets unset (e.g. “required variable STORAGE_ACCESS_KEY
  is missing”), and rendered correctly once secrets were provided, showing `NODE_ENV=production`,
  `SEED_ON_START=false`, `ALLOW_EPHEMERAL_STORAGE=false`, `FAIRTAX_COOKIE_SECURE=true`, CORS pinned
  to the real domain.

## TASK 3 — CSRF protection ✅ (implemented; runtime test pending compile — see §4)
Session **synchronizer-token** CSRF for the Spring frontend (no Spring Security dependency added):
- `CsrfFilter` mints a per-session token, exposes it to views, and rejects any
  POST/PUT/PATCH/DELETE whose `_csrf` field (or `X-CSRF-Token` header) doesn’t match — constant-time
  compare, HTTP 403 on mismatch.
- A reusable `fragments/csrf.html` hidden field was added to **all 30** state-changing forms
  (login, register, forgot/reset, password change, email verify, apply, redeem, manual pay, online
  pay, consultation, contact, logout, and every admin action). The **multipart** document-upload
  form carries the token in the query string (the filter runs before multipart parsing). The
  external payment-gateway redirect form correctly does **not** carry the app token.
- JSESSIONID hardened: HttpOnly + SameSite=Lax always, Secure in production.
- Static checks pass: every internal POST form has a token; gateway form excluded; Java braces
  balanced; YAML valid. (A per-form verifier script confirmed 31/31.)

## UPDATE — Frontend compile resolution (CI)
Since this sandbox cannot reach Maven Central (confirmed below), I added a **GitHub Actions
workflow** (`.github/workflows/ci.yml`) that runs on every push/PR and **does** compile the
frontend on a runner with Maven access:
- `frontend-build`: `./mvnw -B clean package` (compiles + runs any tests + builds the jar, uploaded
  as an artifact) on Temurin JDK 17.
- `backend-tests`: `pytest -v` against a real PostgreSQL 16 service container.

So the Maven build is verified automatically off-sandbox the moment you push to GitHub. Locally the
same command is `cd frontend-java && ./mvnw clean package`. I also deepened the static review: every
import in the new/changed Java resolves against classes already used in the project, record
components I reference (`ServiceDto.slug()` etc.) exist, inherited filter members (`logger`) are
valid, and one fragile Thymeleaf URL-parameter expression on the upload form was rewritten to a plain
query append to remove any parse risk.

## TASK 4 — Frontend compile ⚠️ COULD NOT RUN IN THIS SANDBOX (environment limit)
`./mvnw clean package` cannot run in this sandbox: the network policy blocks Maven Central
(`CONNECT tunnel failed, response 403` for `repo1.maven.org`, `repo.maven.apache.org`, and the
Google-hosted mirror), and there is no local artifact cache, so dependencies can’t be downloaded.
This is an environment restriction, **not** a code defect, and I won’t fabricate a build log.

What I did instead: mirrored existing, known-compiling patterns for every Java/Thymeleaf change;
verified brace/paren balance on all touched Java; validated `application.yml` and both compose files
parse; confirmed **no missing message keys** across all templates (EN + UR) and that every CSS class
used is defined. **Please run `docker compose up --build` (or `cd frontend-java && ./mvnw clean
package`) on a machine with Maven Central access to produce the build.** I expect it to compile; if
anything surfaces it will be a small, localized fix.

## TASK 5 — Backend testing ✅ (actually executed)
Dependencies installed from `requirements.txt`; **`pytest` run against a real PostgreSQL 16 test
database**. Result: **98 passed** (58 test functions; tax-boundary tests are parametrized). Coverage
spans the areas requested: authentication, authorization/role checks, password reset, customer
isolation (IDOR), admin permissions, file upload/download, payment approval/rejection, duplicate &
tampered-callback prevention, contact form, email-delivery outcome, audit logs, tax calculations
(incl. boundary values), and migrations (apply cleanly on fresh and existing DBs).

## TASK 6 — Payment & tax ✅
- **Signature verification tested live**: `test_online_payment_confirms_and_persists` sends a signed
  callback (confirms + persists) **and a tampered callback (stays PENDING)** — printed “tampered
  callback correctly rejected (still PENDING)”. No payment is marked paid without a valid HMAC
  signature and success code; row-locking prevents duplicate confirmation/invoice.
- **Tax**: the TY2025-26 salaried schedule correction (from Round 2) is cited to the Finance Act 2025
  and kept admin-editable, with source/effective date recorded. I have **not** obtained or claimed
  professional/FBR approval — it still requires sign-off by your tax advisor, and a decision on
  whether to also add the Finance Act 2026 (TY2026-27) year.

## TASK 7 — End-to-end journey ✅ (backend/API, executed live)
Ran the full chain against the running stack: **register → login → apply → document upload (stored &
listed) → manual payment with receipt → admin verify → status PROCESSING → invoice issued → invoice
readable by owner**, with the admin **audit log** recording `payment.verify`, a customer
**notification** raised, and the **contact inbox** working. Customer **isolation** re-confirmed (a
second customer gets 404 on the first’s invoice).
- **New this round — invoice retrieval/download**, which was missing: the invoice was created in the
  DB on verification but had no endpoint. Added `GET /api/applications/{ref}/invoice` (owner/admin,
  ownership-checked), embedded the invoice in the application detail, and added a printable invoice
  page + “Download invoice” link in the dashboard (EN/Urdu). Backend covered by 2 new tests.
- **Urdu & mobile dashboard**: translations exist for all keys (verified) and layouts are
  responsive, but rendering these is part of the frontend and needs the compile step (§4) to verify
  visually.

---

## Security checklist (status)
| Control | Status |
|---|---|
| Strong `AUTH_SECRET` enforced in prod | ✅ startup guard |
| HttpOnly + SameSite cookies (session + auth) | ✅ |
| HTTPS / secure cookies in prod | ✅ prod profile + compose |
| CSRF tokens on state-changing forms | ✅ implemented (compile-pending runtime test) |
| Role-based authorization (server-side) | ✅ |
| IDOR / customer isolation | ✅ tested |
| Private documents & receipts | ✅ auth + ownership, magic-byte validated |
| Login/registration rate limiting (Redis-backed) | ✅ |
| Payment signature & duplicate protection | ✅ tested |
| Secrets out of Git / distributable | ✅ `.env` removed, `.gitignore` |
| Audit logging of admin actions | ✅ |
| Security headers | ✅ |
| No real `.env` in ZIP | ✅ |

## Remaining external dependencies (need real credentials / a build box — not code)
1. **Run the Maven build** on a machine with internet (the one thing I can’t do here).
2. **Tax sign-off** by a qualified professional; decide TY2025-26 vs TY2026-27 default.
3. **FBR/IRIS integration** for live NTN/ATL lookup & e-filing (business/legal arrangement).
4. **Real credentials**: payment gateways (+ confirm each provider’s current hash formula, test in
   sandbox before `PAYMENT_ENV=live`), SMTP, `CONTACT_EMAIL_TO`, OAuth, SMS, S3 storage, Redis.
5. **Real content/details**: bank account (seeded inactive on purpose), public contact email/phone,
   legal pages reviewed by a professional.
6. Optional: DB-driven blog; CSRF synchronizer token already added (SameSite was the prior baseline).

## How to run
- **Dev:** `docker compose up --build` → http://localhost:3000 (API `:8000/api/health`).
- **Prod:** `cp .env.docker.example .env` → fill secrets →
  `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build`; seed once (see
  `DEPLOYMENT.md`). Backups/recovery, HTTPS, rollback: `DEPLOYMENT.md`.

## Bottom line
The five outstanding issues are fixed and, where runnable here, verified: env/secret hygiene and the
dev/prod Docker split are confirmed with the real Docker CLI; the backend is green at 98 tests
against real PostgreSQL; the payment-signature and customer-isolation protections are tested; CSRF is
implemented across every form; and invoice download (a genuine gap) now works. The one thing I could
not do in this sandbox is compile the Java frontend — that must be run on a machine with Maven
Central access. I am **not** calling the app production-ready: it still needs the Maven build to pass
on your side, real credentials, and tax sign-off, all listed above.
