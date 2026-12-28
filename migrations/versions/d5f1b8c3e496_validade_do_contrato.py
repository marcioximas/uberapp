"""adiciona validade ao contrato de aluguel

Revision ID: d5f1b8c3e496
Revises: c4e9a2b7d385
Create Date: 2026-12-28 15:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = "d5f1b8c3e496"
down_revision = "c4e9a2b7d385"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("rental_agreements", sa.Column("valid_until", sa.Date(), nullable=True))


def downgrade():
    op.drop_column("rental_agreements", "valid_until")
