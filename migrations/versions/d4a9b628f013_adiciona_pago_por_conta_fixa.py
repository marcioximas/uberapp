"""adiciona quem paga contas fixas

Revision ID: d4a9b628f013
Revises: c8d1a6f4e250
Create Date: 2026-12-08 17:13:00

"""
from alembic import op
import sqlalchemy as sa


revision = "d4a9b628f013"
down_revision = "c8d1a6f4e250"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("recurring_items", sa.Column("paid_by", sa.String(length=20), nullable=True))


def downgrade():
    op.drop_column("recurring_items", "paid_by")
