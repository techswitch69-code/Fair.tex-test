"""add audit_logs table (administrative action trail)

Uses checkfirst so it is a no-op on fresh databases (where the baseline
create_all already created the table) and creates it on existing databases.

Revision ID: 0003_audit_logs
Revises: 0002_verification_codes
Create Date: 2026-12-03
"""
from alembic import op

from app.models import AuditLog

revision = "0003_audit_logs"
down_revision = "0002_verification_codes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    AuditLog.__table__.create(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    AuditLog.__table__.drop(bind=op.get_bind(), checkfirst=True)
