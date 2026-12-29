"""adiciona caução do contrato

Revision ID: f7b3d1e8a925
Revises: e6a2c9d4f817
Create Date: 2026-12-29 12:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = "f7b3d1e8a925"
down_revision = "e6a2c9d4f817"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("rental_agreements", sa.Column("deposit_amount", sa.Numeric(10, 2), nullable=True))
    op.create_table(
        "deposit_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("rental_agreement_id", sa.Integer(), nullable=False),
        sa.Column("entry_date", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("reference", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["rental_agreement_id"], ["rental_agreements.id"]),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade():
    op.drop_table("deposit_entries")
    op.drop_column("rental_agreements", "deposit_amount")
