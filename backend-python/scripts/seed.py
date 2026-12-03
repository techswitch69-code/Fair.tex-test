"""Idempotent database seed.

Bootstraps:
  * an admin user (SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD; in dev a random
    password is generated and printed ONCE when none is set)
  * optional demo customer + staff accounts (SEED_DEMO=true, dev only)
  * one published tax year (2025-2026) with salaried + non-salaried slabs and
    corporate rates — all editable later by an admin
  * a couple of sample services with packages
  * one active receiving (payment) account

Run from the project root:  python scripts/seed.py
"""
from __future__ import annotations

import secrets
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models import (  # noqa: E402
    AccessToken, Application, Consultation, ContactMessage, Notification, Package,
    Payment, PaymentAccount, Service, StatusEvent, TaxSlab, TaxYear, User,
)
from app.ids import reference as make_reference  # noqa: E402
from app.security.passwords import hash_password  # noqa: E402
from app.storage import sha256  # noqa: E402


def _get_or_create_user(db, *, email, full_name, password, role, status="ACTIVE", verified=True):
    existing = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
    if existing:
        return existing, False
    u = User(
        full_name=full_name, email=email.lower(), password_hash=hash_password(password),
        role=role, account_status=status, email_verified=verified, phone_verified=False,
    )
    db.add(u)
    return u, True


def seed_admin(db) -> None:
    email = settings.seed_admin_email or "admin@fairtax.example"
    password = settings.seed_admin_password
    if settings.is_production:
        if not settings.seed_admin_email or not password or len(password) < 12:
            raise SystemExit("In production SEED_ADMIN_EMAIL and SEED_ADMIN_PASSWORD (12+ chars) are required.")
        if email.endswith("@fairtax.example"):
            raise SystemExit("SEED_ADMIN_EMAIL must be a real address in production.")
    generated = None
    if not password:
        generated = secrets.token_urlsafe(12)
        password = generated
    _, created = _get_or_create_user(db, email=email, full_name="FairTax Admin", password=password, role="ADMIN")
    if created and generated:
        print(f"\n  Admin created: {email}\n  One-time password (dev only): {generated}\n  Change it on first login.\n")
    elif created:
        print(f"  Admin created: {email}")
    else:
        print(f"  Admin already exists: {email} (password left unchanged)")


def seed_demo(db) -> None:
    if settings.seed_demo != "true" or settings.is_production:
        return
    _get_or_create_user(db, email="customer@demo.test", full_name="Demo Customer", password="Demo@12345", role="CUSTOMER")
    _get_or_create_user(db, email="staff@demo.test", full_name="Demo Staff", password="Staff@12345", role="STAFF")
    print("  Demo accounts: customer@demo.test / Demo@12345, staff@demo.test / Staff@12345")


def seed_staging_demo(db) -> None:
    """Populate a STAGING preview so the admin dashboard is testable immediately.

    Opt-in via SEED_STAGING_DEMO=true (runs even in production-mode staging). All
    data is FICTIONAL. Idempotent: skips if the demo customer already exists.
    Creates: an active fictional bank account, a demo customer + staff, three
    sample applications (submitted / payment-pending with a PENDING payment to
    verify / processing), a consultation and a contact message.
    """
    if settings.seed_staging_demo != "true":
        return
    if db.scalar(select(User).where(func.lower(User.email) == "customer@demo.test")):
        print("  Staging demo already present")
        return

    # Active fictional receiving account (so bank-transfer + the pending payment work).
    if not db.scalar(select(PaymentAccount).where(PaymentAccount.active.is_(True))):
        db.add(PaymentAccount(
            seed_key="staging-demo-bank", display_name="FairTax Staging Bank (TEST)",
            provider="Bank", account_holder="FairTax Solutions (TEST)",
            account_number="1234567890", iban="PK00TEST0001234567890",
            instructions="FICTIONAL staging account — do not send real money.",
            currency="PKR", active=True, priority=0,
        ))
    account = db.scalar(select(PaymentAccount).where(PaymentAccount.active.is_(True)))

    customer, _ = _get_or_create_user(db, email="customer@demo.test", full_name="Demo Customer",
                                      password="Demo@12345", role="CUSTOMER")
    _get_or_create_user(db, email="staff@demo.test", full_name="Demo Staff",
                        password="Staff@12345", role="STAFF")
    db.flush()

    def _service(slug):
        return db.scalar(select(Service).where(Service.slug == slug))

    def _app(service, status, amount, year="2025-2026"):
        app = Application(reference=make_reference("TX"), user_id=customer.id,
                          service_id=service.id, tax_year=year, amount=amount,
                          form_data={"demo": True, "fullName": "Demo Customer"}, status=status)
        db.add(app)
        db.flush()
        db.add(StatusEvent(application_id=app.id, status=status, note="Seeded staging demo."))
        return app

    itr = _service("income-tax-return")
    ntn = _service("ntn-registration")

    if itr:
        _app(itr, "SUBMITTED", itr.price or 3900)
    if ntn:
        # Payment-pending application with a PENDING payment for the admin to verify/reject.
        app2 = _app(ntn, "PAYMENT_PENDING", ntn.price or 1500)
        db.add(Payment(application_id=app2.id, amount=app2.amount, method="bank_transfer",
                       status="PENDING", reference="DEMO-TXN-0001",
                       payment_account_id=account.id if account else None))
        db.add(Notification(user_id=customer.id, title=f"Payment received for {app2.reference}",
                            body="We are verifying your bank-transfer payment."))
    if itr:
        _app(itr, "PROCESSING", itr.price or 3900)

    db.add(Consultation(user_id=customer.id, name="Demo Caller", phone="+923001234567",
                        status="NEW"))
    db.add(ContactMessage(name="Demo Visitor", email="visitor@demo.test",
                          subject="Question about filing",
                          message="This is a seeded staging contact message for testing the inbox."))
    print("  Staging demo seeded: customer@demo.test / Demo@12345 (+ sample applications, "
          "a pending payment to verify, a consultation and a contact message)")


# ─────────────────────────────────────────────────────────────────────────────
# TAX RATES — TAX YEAR 2025-26 (Finance Act 2025; effective 1 July 2025).
#
# SOURCE / EFFECTIVE DATE: Income Tax Ordinance 2001, First Schedule, as amended
# by the Finance Act 2025. The salaried schedule below reflects the Finance Act
# 2025 relief (e.g. the 600,001–1,200,000 band cut from 5% to 1%) and the 9%
# Section 4AB surcharge for salaried individuals above PKR 10,000,000.
#
# ⚠️ MUST be confirmed by a qualified tax professional against the official FBR
# text before go-live, and before each new tax year. Finance Act 2026 (tax year
# 2026-27, effective 1 July 2026) changed the salaried upper brackets again
# (35% threshold raised to PKR 7,000,000); add that year via the admin dashboard
# when you begin filing for it. These values are editable in Admin → Tax Years.
# ─────────────────────────────────────────────────────────────────────────────
SALARIED_SLABS = [
    # (lower_bound, rate, fixed_tax at start of band) — TY2025-26 (Finance Act 2025).
    (0, 0.00, 0),
    (600000, 0.01, 0),
    (1200000, 0.11, 6000),
    (2200000, 0.23, 116000),
    (3200000, 0.30, 346000),
    (4100000, 0.35, 616000),
]
NON_SALARIED_SLABS = [
    # Non-salaried individuals & AOPs — TY2025-26 (unchanged band structure).
    (0, 0.00, 0),
    (600000, 0.15, 0),
    (1200000, 0.20, 90000),
    (1600000, 0.30, 170000),
    (3200000, 0.40, 650000),
    (5600000, 0.45, 1610000),
]

# ─────────────────────────────────────────────────────────────────────────────
# TAX RATES — TAX YEAR 2026-27 (Finance Act 2026; effective 1 July 2026).
#
# SOURCE: Finance Act 2026 (enacted 27 June 2026), Income Tax Ordinance 2001,
# First Schedule. The salaried schedule was restructured from six to eight bands
# (0% up to 600,000; 35% above 7,000,000), the 2.2m–3.2m rate cut from 23% to 20%,
# and the Section 4AB salaried surcharge ABOLISHED (was 9% in TY2025-26).
# Corroborated by EY, PwC, KPMG, Dawn, Tribune and ProPakistani coverage (June–
# Aug 2026). Base amounts are internally consistent with the marginal rates.
#
# ⚠️ Non-salaried/AOP slabs and corporate rates are carried over from TY2025-26
# (PwC shows them unchanged for 2026-27) and the non-salaried surcharge is kept
# at 10% — these, and the super-tax changes in the Act, MUST be confirmed by a
# qualified tax professional against the official FBR text before go-live.
# ─────────────────────────────────────────────────────────────────────────────
SALARIED_SLABS_2027 = [
    (0, 0.00, 0),
    (600000, 0.01, 0),
    (1200000, 0.11, 6000),
    (2200000, 0.20, 116000),
    (3200000, 0.25, 316000),
    (4100000, 0.29, 541000),
    (5600000, 0.32, 976000),
    (7000000, 0.35, 1424000),
]
# Non-salaried/AOP bands carried over from TY2025-26 (confirm for 2026-27).
NON_SALARIED_SLABS_2027 = list(NON_SALARIED_SLABS)


def seed_tax_year(db) -> None:
    year = db.scalar(select(TaxYear).where(TaxYear.year == "2025-2026"))
    if year:
        print("  Tax year 2025-2026 already present")
        return
    year = TaxYear(
        year="2025-2026", label="Tax Year 2025-2026", active=True, published=True, is_default=True,
        # Section 4AB surcharge: 9% (salaried) / 10% (non-salaried & AOP) over PKR 10,000,000.
        surcharge_threshold=10000000, surcharge_rate=0.09,
        non_salaried_surcharge_threshold=10000000, non_salaried_surcharge_rate=0.10,
        company_rate=0.29, small_company_rate=0.20, banking_rate=0.39, min_turnover_rate=0.0125,
        effective_date=datetime(2025, 7, 1),
        legislation_ref="Finance Act 2025 — Income Tax Ordinance 2001, First Schedule",
        notes=("Salaried & non-salaried slabs and corporate rates per Finance Act 2025 "
               "(TY2025-26, effective 1 July 2025). CONFIRM against the official FBR text "
               "with a qualified tax professional before go-live. Finance Act 2026 (TY2026-27) "
               "revised the salaried upper brackets — add that year here when filing for it."),
    )
    db.add(year)
    db.flush()
    for i, (lb, rate, fixed) in enumerate(SALARIED_SLABS):
        db.add(TaxSlab(tax_year_id=year.id, category="SALARIED", lower_bound=lb, rate=rate, fixed_tax=fixed, sort_order=i))
    for i, (lb, rate, fixed) in enumerate(NON_SALARIED_SLABS):
        db.add(TaxSlab(tax_year_id=year.id, category="NON_SALARIED", lower_bound=lb, rate=rate, fixed_tax=fixed, sort_order=i))
    print("  Tax year 2025-2026 seeded (salaried + non-salaried slabs, corporate rates)")


def seed_tax_year_2027(db) -> None:
    """Add TAX YEAR 2026-27 (Finance Act 2026) as a published, selectable year.

    Added as a NEW record (never overwriting TY2025-26). It is NOT set as the
    default here so existing data/behaviour is preserved; an admin can make it
    the active default from Tax-Year management once you begin filing for it.
    """
    year = db.scalar(select(TaxYear).where(TaxYear.year == "2026-2027"))
    if year:
        print("  Tax year 2026-2027 already present")
        return
    year = TaxYear(
        year="2026-2027", label="Tax Year 2026-2027", active=True, published=True, is_default=False,
        # Salaried Section 4AB surcharge ABOLISHED in Finance Act 2026 (rate 0).
        surcharge_threshold=10000000, surcharge_rate=0.0,
        # Non-salaried/AOP surcharge carried over (CONFIRM for 2026-27).
        non_salaried_surcharge_threshold=10000000, non_salaried_surcharge_rate=0.10,
        company_rate=0.29, small_company_rate=0.20, banking_rate=0.39, min_turnover_rate=0.0125,
        effective_date=datetime(2026, 7, 1),
        legislation_ref="Finance Act 2026 — Income Tax Ordinance 2001, First Schedule",
        notes=("Salaried slabs restructured to 8 bands (0% up to 600k, 35% above 7m; 2.2m–3.2m "
               "cut to 20%) and the salaried surcharge abolished, per Finance Act 2026 (effective "
               "1 July 2026). Non-salaried/AOP slabs, corporate rates and the non-salaried "
               "surcharge are carried over from TY2025-26 and MUST be confirmed by a qualified "
               "tax professional against the official FBR text before this year is used for filing. "
               "Set this year as the default in Tax-Year management when appropriate."),
    )
    db.add(year)
    db.flush()
    for i, (lb, rate, fixed) in enumerate(SALARIED_SLABS_2027):
        db.add(TaxSlab(tax_year_id=year.id, category="SALARIED", lower_bound=lb, rate=rate, fixed_tax=fixed, sort_order=i))
    for i, (lb, rate, fixed) in enumerate(NON_SALARIED_SLABS_2027):
        db.add(TaxSlab(tax_year_id=year.id, category="NON_SALARIED", lower_bound=lb, rate=rate, fixed_tax=fixed, sort_order=i))
    print("  Tax year 2026-2027 seeded (Finance Act 2026; published, not default)")


SERVICES = [
    {
        "slug": "income-tax-return", "title": "Income Tax Return", "category": "Individual",
        "short_desc": "File your annual income tax return with FBR.",
        "description": "End-to-end filing of your annual income tax return, including wealth statement.",
        "price_mode": "from", "price": 3900,
        "packages": [
            {"name": "Basic", "slug": "itr-basic", "price": 3900, "processing_time": "3-5 days", "support_level": "Email"},
            {"name": "Standard", "slug": "itr-standard", "price": 6900, "processing_time": "2-3 days", "support_level": "Priority", "popular": True},
        ],
    },
    {
        "slug": "ntn-registration", "title": "NTN Registration - Individual", "category": "Registration",
        "short_desc": "Get your National Tax Number as an individual.",
        "description": "Registration of your NTN with FBR for salaried or business individuals.",
        "price_mode": "fixed", "price": 1500, "packages": [],
    },
    {
        "slug": "company-registration", "title": "Company Registration", "category": "Business",
        "short_desc": "Register a private limited company with SECP.",
        "description": "Full SECP company incorporation including name reservation and digital signature.",
        "price_mode": "from", "price": 25000,
        "packages": [
            {"name": "SMC", "slug": "company-smc", "price": 25000, "processing_time": "5-7 days", "support_level": "Priority"},
            {"name": "Private Ltd", "slug": "company-pvt", "price": 35000, "processing_time": "7-10 days", "support_level": "Dedicated", "popular": True},
        ],
    },
    {
        "slug": "sales-tax-registration", "title": "Sales Tax Registration", "category": "Business",
        "short_desc": "Register for sales tax (GST / PST) with FBR or the provincial authority.",
        "description": "Sales tax registration for businesses, including documentation and submission.",
        "price_mode": "from", "price": 8000, "packages": [],
    },
    {
        "slug": "intellectual-property", "title": "Intellectual Property", "category": "Business",
        "short_desc": "Trademark, brand and patent registration.",
        "description": "Protect your brand with trademark and intellectual-property registration.",
        "price_mode": "quote", "price": None, "packages": [],
    },
    {
        "slug": "usa-llc-tax-filing", "title": "USA LLC & Tax Filing", "category": "USA",
        "short_desc": "Form a US LLC and file US taxes from Pakistan.",
        "description": "USA LLC formation and US tax filing support for Pakistani residents.",
        "price_mode": "quote", "price": None, "packages": [],
    },
    {
        "slug": "usa-llc-complete-package", "title": "USA LLC Complete Package", "category": "USA",
        "short_desc": "LLC formation + EIN + US business bank account setup.",
        "description": "End-to-end US company setup for non-residents: LLC/Corp formation in your chosen state, "
                       "EIN (tax ID) application, and guidance to open a US business bank account. State fees billed at cost.",
        "price_mode": "quote", "price": None, "currency": "USD",
        "requirements": ["Proposed LLC name & state", "Owner passport / CNIC", "Business activity description", "US mailing/registered-agent (we can provide)"],
        "packages": [],
    },
    {
        "slug": "usa-ein-registration", "title": "US EIN Registration", "category": "USA",
        "short_desc": "Get your US Employer Identification Number (tax ID).",
        "description": "Application and acquisition of an EIN for your US company, required for banking, taxes and payment processors.",
        "price_mode": "quote", "price": None, "currency": "USD", "packages": [],
    },
    {
        "slug": "usa-itin", "title": "US ITIN for Non-US Citizens", "category": "USA",
        "short_desc": "Individual Taxpayer ID for non-US citizens.",
        "description": "ITIN application support — a substitute for an SSN that lets non-US citizens file US taxes and open accounts.",
        "price_mode": "quote", "price": None, "currency": "USD", "packages": [],
    },
    {
        "slug": "usa-federal-state-tax-filing", "title": "US Federal & State Tax Filing", "category": "USA",
        "short_desc": "File your US federal and state returns.",
        "description": "Preparation and filing of US federal income tax and applicable state returns for your US company.",
        "price_mode": "quote", "price": None, "currency": "USD", "packages": [],
    },
    {
        "slug": "usa-trademark-registration", "title": "US Trademark Registration", "category": "USA",
        "short_desc": "Protect your brand with a US trademark.",
        "description": "US trademark search and registration to protect your business and brand identity in the United States.",
        "price_mode": "quote", "price": None, "currency": "USD", "packages": [],
    },
]


# Document / information requirements shown on each service (by slug).
REQUIREMENTS = {
    "income-tax-return": [
        "Color copy of CNIC",
        "Salary certificate or last 12 months' payslips",
        "Annual bank statement(s)",
        "Details of other income (rent, profit on savings, etc.)",
        "Investments & tax credits for the year (shares, insurance, pension)",
        "Tax-deduction / withholding certificates",
        "Details of assets & liabilities (for the wealth statement)",
    ],
    "ntn-registration": [
        "Color copy of CNIC",
        "Working email address and mobile number registered in your name",
        "Proof of income / employment (salary certificate) or business details",
        "Latest paid electricity bill",
        "Residential address",
    ],
    "company-registration": [
        "Three proposed names of the company",
        "Clear scanned CNIC copies of all proposed directors / subscribers",
        "Registered / correspondence address of the proposed company",
        "Principal line of business of the proposed company",
        "Nature of the business activity",
        "Authorized capital",
        "Paid-up capital",
        "Value per share (e.g. Rs. 10, Rs. 50 or Rs. 100)",
        "Shareholding agreed for each director / subscriber",
        "Name of the Chief Executive of the proposed company",
        "Telephone numbers and email IDs of all proposed directors",
        "SECP login details of the directors / subscribers (if any)",
    ],
    "sales-tax-registration": [
        "NTN of the business",
        "Color copy of CNIC of the owner / partners / directors",
        "Bank account maintenance certificate",
        "Latest paid electricity bill of the business premises",
        "Rent agreement or ownership documents of the premises",
        "Business letterhead",
        "GPS-tagged photos of the business premises (for FBR verification)",
    ],
    "intellectual-property": [
        "TM-1 form in duplicate",
        "Six representations of the trademark on durable paper (13×8 inch)",
        "CNIC of the trademark holder / partners",
        "Specification of goods or services and the class to protect",
        "Residential address of the holder or business letterhead",
        "Logo / wordmark file (if applicable)",
    ],
    "usa-llc-tax-filing": [
        "Proposed LLC name and the US state",
        "Owner passport or CNIC copy",
        "Business activity description",
        "US mailing / registered-agent address (we can provide)",
        "Contact email and phone number",
    ],
    "usa-llc-complete-package": [
        "Proposed LLC / Corp name and chosen state",
        "Owner passport copy",
        "Business activity description",
        "Personal address and contact details",
        "Registered agent & US address (we can assist)",
    ],
    "usa-ein-registration": [
        "Formed US company details (name, state, formation documents)",
        "Responsible party's passport or SSN / ITIN (if any)",
        "US business address",
        "Business activity description",
    ],
    "usa-itin": [
        "Valid passport (certified copy)",
        "Reason for applying (US tax filing, bank account, etc.)",
        "US tax return or supporting documents (where applicable)",
        "Foreign address and contact details",
    ],
    "usa-federal-state-tax-filing": [
        "US company EIN and formation documents",
        "Annual income / expense records (bookkeeping)",
        "Bank statements of the US business account",
        "Owner ITIN / SSN and ownership details",
    ],
    "usa-trademark-registration": [
        "Trademark name / logo file",
        "Goods or services and the class to protect",
        "Owner / company details and address",
        "Specimen of use (if already in use)",
    ],
}

COMPLETION = {
    "income-tax-return": "2 – 3 working days",
    "ntn-registration": "1 – 2 working days",
    "company-registration": "5 – 10 working days",
    "sales-tax-registration": "3 – 5 working days",
    "intellectual-property": "As per IPO-Pakistan timelines",
    "usa-llc-tax-filing": "7 – 14 working days",
    "usa-llc-complete-package": "10 – 20 working days",
    "usa-ein-registration": "1 – 4 weeks",
    "usa-itin": "6 – 10 weeks (IRS)",
    "usa-federal-state-tax-filing": "As per US filing season",
    "usa-trademark-registration": "As per USPTO timelines",
}


def seed_services(db) -> None:
    for i, sv in enumerate(SERVICES):
        slug = sv["slug"]
        reqs = sv.get("requirements") or REQUIREMENTS.get(slug, [])
        completion = COMPLETION.get(slug)
        existing = db.scalar(select(Service).where(Service.slug == slug))
        if existing:
            # Backfill requirements / completion time on already-seeded services
            # (so an existing database picks them up without being wiped).
            if not existing.requirements and reqs:
                existing.requirements = reqs
            if not existing.completion_time and completion:
                existing.completion_time = completion
            continue
        service = Service(
            slug=slug, title=sv["title"], category=sv["category"], short_desc=sv["short_desc"],
            description=sv["description"], price_mode=sv["price_mode"], price=sv.get("price"),
            currency="PKR", pricing_active=True, active=True, sort_order=i,
            requirements=reqs, completion_time=completion,
        )
        db.add(service)
        db.flush()
        for j, pk in enumerate(sv.get("packages", [])):
            db.add(Package(
                service_id=service.id, name=pk["name"], slug=pk["slug"], price=pk["price"],
                processing_time=pk["processing_time"], support_level=pk["support_level"],
                popular=pk.get("popular", False), sort_order=j,
            ))
    print(f"  Services ensured ({len(SERVICES)} definitions)")


def seed_payment_account(db) -> None:
    existing = db.scalar(select(PaymentAccount).where(PaymentAccount.seed_key == "primary-bank"))
    if existing:
        return
    # Seeded INACTIVE with placeholder details on purpose: a customer must never
    # be shown dummy bank details to pay into. Until an admin enters the real
    # account in Admin → Payment accounts and activates it, the manual-transfer
    # flow returns a clear "payment details not configured yet" message.
    db.add(PaymentAccount(
        seed_key="primary-bank", display_name="[CONFIGURE] Primary bank account",
        provider="Bank", account_holder="REPLACE WITH YOUR ACCOUNT TITLE",
        account_number="REPLACE", iban="REPLACE",
        instructions="Placeholder — replace with your real bank details in Admin → "
                     "Payment accounts, then set this account active.",
        currency="PKR", active=False, priority=0,
    ))
    print("  Payment account seeded INACTIVE (enter real details in admin, then activate)")


def main() -> None:
    db = SessionLocal()
    try:
        print("Seeding database...")
        seed_admin(db)
        seed_demo(db)
        seed_tax_year(db)
        seed_tax_year_2027(db)
        seed_services(db)
        seed_payment_account(db)
        seed_staging_demo(db)
        db.commit()
        print("Seed complete.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
