"""add rate_limits table (DB-backed rate limiter — free Redis alternative)

Idempotent (checkfirst): no-op where the baseline create_all already made it.

Revision ID: 0004_rate_limits
Revises: 0003_audit_logs
Create Date: 2026-12-03
"""
from alembic import op

from app.models import RateLimit

revision = "0004_rate_limits"
down_revision = "0003_audit_logs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    RateLimit.__table__.create(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    RateLimit.__table__.drop(bind=op.get_bind(), checkfirst=True)
