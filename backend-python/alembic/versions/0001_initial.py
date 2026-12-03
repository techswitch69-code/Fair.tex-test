"""initial schema (baseline)

Creates the full schema directly from the SQLAlchemy metadata so the baseline
always matches the models exactly, including native enum types and the partial
unique indexes (payments_one_pending_per_app, invoices_one_per_application,
payment_accounts_seed_key_key).

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-01
"""
from alembic import op

from app.database import Base
import app.models  # noqa: F401  (populate metadata)

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
