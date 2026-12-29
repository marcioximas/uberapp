"""adiciona motorista responsável e acerto da multa

Revision ID: e6a2c9d4f817
Revises: d5f1b8c3e496
Create Date: 2026-12-29 11:30:00

"""
from alembic import op
import sqlalchemy as sa


revision = "e6a2c9d4f817"
down_revision = "d5f1b8c3e496"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("fines") as batch_op:
        batch_op.add_column(sa.Column("driver_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("driver_paid_date", sa.Date(), nullable=True))
        batch_op.create_foreign_key("fk_fines_driver_id", "drivers", ["driver_id"], ["id"])


def downgrade():
    with op.batch_alter_table("fines") as batch_op:
        batch_op.drop_constraint("fk_fines_driver_id", type_="foreignkey")
        batch_op.drop_column("driver_paid_date")
        batch_op.drop_column("driver_id")
