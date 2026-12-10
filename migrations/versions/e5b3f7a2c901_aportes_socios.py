"""aportes mensais dos sócios

Revision ID: e5b3f7a2c901
Revises: d4a9b628f013
Create Date: 2026-12-10 10:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = "e5b3f7a2c901"
down_revision = "d4a9b628f013"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "partner_contributions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("partner", sa.String(length=20), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("day_of_month", sa.Integer(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_table(
        "partner_contribution_occurrences",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "contribution_id",
            sa.Integer(),
            sa.ForeignKey("partner_contributions.id"),
            nullable=False,
        ),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False, server_default="pending"),
        sa.Column("received_date", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("contribution_id", "due_date", name="uq_contribution_due_date"),
    )


def downgrade():
    op.drop_table("partner_contribution_occurrences")
    op.drop_table("partner_contributions")
