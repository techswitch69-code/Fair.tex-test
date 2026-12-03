"""add verification_codes table (email/phone OTP)

Uses checkfirst so it is a no-op on fresh databases (where the baseline
create_all already created the table) and creates it on existing databases.

Revision ID: 0002_verification_codes
Revises: 0001_initial
Create Date: 2026-12-01
"""
from alembic import op

from app.models import VerificationCode

revision = "0002_verification_codes"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    VerificationCode.__table__.create(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    VerificationCode.__table__.drop(bind=op.get_bind(), checkfirst=True)
