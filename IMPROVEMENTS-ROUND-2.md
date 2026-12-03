# FairTax Solutions — Improvements (Round 2) & Remaining Limitations

**Date:** 3 December 2026. This round implements the concrete, testable items from the master
development instruction, on top of the earlier audit (persistence verified, 50→**96 backend tests
passing**, contact-form gap fixed). Every backend change was run and tested live against PostgreSQL.

---

## A. Completed in this round

### 1. Tax engine — corrected TY2025-26 salaried schedule (important)
The seed labelled the tax year "2025-2026" but shipped the **older 2024-25 salaried rates** (5% first
band, 10% surcharge). Verified against reporting on the Finance Act 2025 and PwC's tax summary, the
schedule was corrected to the **Finance Act 2025 (TY2025-26)** values:

| Annual taxable income (PKR) | Rate | Base tax |
|---|---|---|
| 0 – 600,000 | 0% | 0 |
| 600,001 – 1,200,000 | 1% | 0 |
| 1,200,001 – 2,200,000 | 11% | 6,000 |
| 2,200,001 – 3,200,000 | 23% | 116,000 |
| 3,200,001 – 4,100,000 | 30% | 346,000 |
| Over 4,100,000 | 35% | 616,000 |

Section 4AB surcharge set to **9%** (salaried) over PKR 10,000,000. Non-salaried/AOP slabs and
corporate rates (29% company, 20% small company, 39% banking, 1.25% minimum turnover) were checked
against PwC and are correct — left unchanged. Source and effective date are recorded on the tax-year
record (`legislation_ref`, `effective_date`, `notes`) and in `scripts/seed.py`. Verified live: the
calculator now returns 162,000 at 2.4M (was 230,000), 6,000 at 1.2M, and a 9% surcharge above 10M.

**Added 40+ boundary-value tests** (`tests/test_tax_boundaries.py`) hitting every slab edge
(lower bound, −1, +1) for salaried, non-salaried and corporate, checked against an independent
re-computation and bound to the actual seeded rates.

> ⚠️ Tax rates must still be confirmed by a qualified tax professional against the official FBR text
> before go-live. Finance Act 2026 (TY2026-27) changed the salaried upper brackets again (35%
> threshold raised to PKR 7,000,000); add that year via **Admin → Tax Years** when you begin filing
> for it. All tax-year configs remain fully editable in the admin dashboard.

### 2. Audit logging for administrative actions
New `audit_logs` table (migration `0003`, idempotent), an `audit.record_audit()` helper, and a
read-only admin view (`GET /api/admin/audit-logs`, paginated; `/admin/audit-logs` page). Wired into
the money/trust-critical actions: **payment verify**, **payment reject**, **access-key create**, and
**access-key revoke** — each records the actor, entity, and detail, committed atomically with the
action. Covered by tests; verified live.

### 3. Contact form — dedicated recipient & honest delivery
Added `CONTACT_EMAIL_TO` (falls back to `SMTP_FROM`) so contact messages are never sent to the
visitor's own address — the specific bug called out in the instruction. The endpoint now reports the
**true** delivery outcome (`emailed: true/false`) and logs failures instead of silently claiming
success. The message is always persisted regardless of email delivery.

### 4. Security / secret hygiene
- Added a root `.gitignore` that excludes `.env`, build artifacts and `.storage`.
- Rotated the real `AUTH_SECRET` out of the shipped `.env` and replaced it with a clearly
  dev-only placeholder plus a loud production warning; `SEED_ADMIN_PASSWORD` marked dev-only.
- Confirmed existing strong controls already in place: Redis-backed rate limiting with safe
  in-process fallback, magic-byte upload validation, HMAC-verified payment callbacks, HttpOnly +
  SameSite=Lax cookies (baseline CSRF protection), IDOR checks, security headers.

### 5. SEO
- Open Graph + Twitter-card meta and a `<link rel="canonical">` added to the shared layout.
- `robots.txt` (allows public pages, disallows `/admin`, `/dashboard`, `/login`, `/register`) and a
  dynamic `sitemap.xml` built from the live service catalogue, both with absolute URLs derived from
  the request (no hardcoded domain) — new `SeoController`.

### 6. Admin UX
- **Contact inbox** page (`/admin/contacts`) and **Audit log** page (`/admin/audit-logs`) added to
  the admin nav, with backend endpoints and bilingual (English/Urdu) labels.
- Admin overview now includes a `contactMessages` count.

### 7. Public placeholders removed
- The Contact page no longer shows `[placeholder]` email/phone. Details are now config-driven
  (`FAIRTAX_CONTACT_EMAIL` / `FAIRTAX_CONTACT_PHONE`); when unset the field is hidden with a neutral
  "being finalised" note rather than fake data.
- The seeded bank account is now **inactive** with clearly-marked `REPLACE` placeholders, so a
  customer is never shown dummy bank details — the manual-payment flow cleanly returns "payment
  details not configured yet" until an admin enters real details and activates the account.

---

## B. Remaining limitations / external dependencies (not code)

1. **Frontend compile not run here.** The sandbox blocks Maven Central, so the Spring Boot app could
   not be compiled in this environment. All Java/Thymeleaf changes mirror existing patterns and pass
   a structural check, but you must run `docker compose up --build` (or `mvn package`) on your machine
   to produce the build artifact. This is an environment limit, not a code issue.
2. **Tax rates need professional sign-off** (see §A.1) and a decision on whether the default year
   should be TY2025-26 or TY2026-27 given your filing calendar.
3. **FBR/IRIS integration** — live NTN/ATL lookup and automated e-filing require FBR access
   (befiler has this via a registered tax firm). The NTN finder remains honestly informational.
4. **Real credentials required before go-live:** payment gateways (JazzCash/Easypaisa — confirm the
   current hash formula per provider and test in sandbox), SMTP, OAuth, SMS, object storage (S3),
   Redis (if multi-instance), and real bank/contact details.
5. **Blog is static** (3 articles); the `blog_posts` table and an admin editor are not wired — a
   candidate next feature, same pattern as the contact fix.
6. **CSRF defence-in-depth** — cookies are SameSite=Lax (baseline protection). Synchronizer-token
   CSRF for the form POSTs is a recommended hardening (needs Spring Security or a token filter).

---

## C. Test results
- Backend: **96 passed** (`pytest`) against live PostgreSQL — includes new contact, audit and
  tax-boundary tests. Migrations apply cleanly on both a fresh DB and over existing data.
- Frontend: not compiled here (see B.1); structural checks pass.

## D. Start / deploy
- Local: `docker compose up --build` → site `http://localhost:3000`, API `:8000/api/health`.
- Production deploy, backups and recovery: see `DEPLOYMENT.md` (now includes the new env vars).
