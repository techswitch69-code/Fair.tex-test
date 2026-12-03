# FairTax Solutions — Redesign Notes (Phase 1)

This documents what was done in the first redesign pass against the master brief,
and what remains. It is intentionally honest about scope.

## Done in Phase 1 (verified)

**Build fix**
- `frontend-java/pom.xml`: Java target changed **21 → 17** so the app builds on
  a Java 17 JDK (Spring Boot 3.4 fully supports 17; no 21-only code is used).

**Brand design system** (`frontend-java`)
- New palette applied in `tailwind.config.js`: deep navy `#0B1730`, primary
  emerald `#087F68`, dark emerald `#066653`, champagne gold `#D5AC62`, surface
  `#F5F7FA`, ink text `#17243A`, muted `#667085`, border `#E4E9F0`.
- Font system switched to **Manrope** (with Inter / Noto Naskh Arabic fallback;
  Urdu uses a naskh face in RTL).
- Component classes rebuilt in `src/main/tailwind/input.css`: buttons (primary /
  accent / gold / outline / ghost), inputs, cards, badges, chips, gradients,
  focus-visible rings, and a reduced-motion rule. CSS recompiled to
  `static/css/app.css`.

**Original logo + favicon** (no emoji, no competitor assets)
- `static/img/logo-mark.svg` — a shield (trust) containing an upward growth line
  (finance) with a gold node (premium). Wired into the header and footer.
- `static/favicon.svg` — matching icon used as the browser/app icon.

**Homepage upgrade** (`templates/index.html`)
- New hero: "Tax filing made simple. Your finances, in good hands." with primary
  CTA "File your tax return" and secondary "Explore our services", plus trust
  points and a **custom** dashboard-preview card (no external images, so no
  broken links or layout shift).
- Trust bar, a **How It Works** 3-step section (`#how`, linked from the nav), the
  Why-FairTax section, and a navy CTA band.
- All copy added to `messages.properties` and `messages_ur.properties`
  (English + Urdu), so the whole homepage is bilingual.

**Accessibility touches**
- Skip-to-content link, semantic landmarks, focus-visible rings, alt text on the
  logo, status not conveyed by colour alone (text labels on badges).

**Verified**
- Tailwind CSS compiles cleanly (`npm run build:css`).
- Backend test suite: **25 passed** (`pytest`).

## Not done yet (honest remaining scope from the master brief)

These are real, sizeable pieces that a single pass cannot complete truthfully:

- **Admin dashboard** (users, applications, payments review, services/pricing,
  tax-year config, audit log) — backend endpoints for most of this are not built
  either; this is the largest remaining area.
- **Service detail content**, dedicated **About / Contact / How-It-Works** pages,
  and **legal pages** (Privacy, Terms, Refund, Disclaimer) — need real business
  content; should use clearly-labelled placeholders until the owner provides it.
- **Auth completeness**: email/phone verification, password reset/change screens
  (backend has the session-version mechanism; the flows/pages are not built).
- **Multi-step application workflow** (progress indicator, document upload step,
  review page) — current apply flow is single-form.
- **SEO**: sitemap.xml, robots.txt, Open Graph images, per-page canonical URLs.
- **Professional photography**: the brief wants licensed imagery; none is bundled
  (only the custom SVG illustration), to avoid broken/unlicensed image links.
- **Full responsive + visual QA with screenshots**, and a frontend test suite.
- **Java compile/run was not verified in this environment** (Maven Central is
  blocked here); it must be built on your machine with `mvn spring-boot:run`.

## Production verdict

**NOT READY FOR PRODUCTION.** This is a development build: default dev secrets,
demo seeding, local-disk storage, no HTTPS/reverse proxy, admin UI incomplete,
and legal pages absent. It is suitable for local development and design review.
See `backend-python/README.md` and the brief's section 19 for the hardening
checklist before any public launch.
