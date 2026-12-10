"""aportes automáticos para contas fixas pagas por sócios

Revision ID: f1a8d3c6b742
Revises: e5b3f7a2c901
Create Date: 2026-12-10 11:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = "f1a8d3c6b742"
down_revision = "e5b3f7a2c901"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("partner_contribution_occurrences") as batch:
        batch.add_column(sa.Column("partner", sa.String(length=20), nullable=True))
        batch.add_column(sa.Column("recurring_occurrence_id", sa.Integer(), nullable=True))
        batch.alter_column("contribution_id", existing_type=sa.Integer(), nullable=True)
        batch.create_foreign_key(
            "fk_aporte_recurring_occurrence",
            "recurring_occurrences",
            ["recurring_occurrence_id"],
            ["id"],
        )
        batch.create_unique_constraint(
            "uq_aporte_recurring_occurrence", ["recurring_occurrence_id"]
        )

    op.execute(
        "UPDATE partner_contribution_occurrences SET partner = ("
        "SELECT partner FROM partner_contributions "
        "WHERE partner_contributions.id = partner_contribution_occurrences.contribution_id)"
    )

    with op.batch_alter_table("partner_contribution_occurrences") as batch:
        batch.alter_column("partner", existing_type=sa.String(length=20), nullable=False)


def downgrade():
    op.execute(
        "DELETE FROM partner_contribution_occurrences WHERE contribution_id IS NULL"
    )
    with op.batch_alter_table("partner_contribution_occurrences") as batch:
        batch.drop_constraint("uq_aporte_recurring_occurrence", type_="unique")
        batch.drop_constraint("fk_aporte_recurring_occurrence", type_="foreignkey")
        batch.drop_column("recurring_occurrence_id")
        batch.drop_column("partner")
        batch.alter_column("contribution_id", existing_type=sa.Integer(), nullable=False)
