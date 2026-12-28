"""adiciona pagadores alternativos ao motorista

Revision ID: b3d8f1a6c274
Revises: a9c2e5d8f317
Create Date: 2026-12-28 10:50:00

"""
from alembic import op
import sqlalchemy as sa


revision = "b3d8f1a6c274"
down_revision = "a9c2e5d8f317"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("drivers", sa.Column("payer_names", sa.String(length=255), nullable=True))


def downgrade():
    op.drop_column("drivers", "payer_names")
