"""fila de revisao para respostas do Google Forms

Revision ID: b7e2c4a910df
Revises: a1c4e7d9b312
Create Date: 2026-10-25 15:20:00

"""
from alembic import op
import sqlalchemy as sa


revision = "b7e2c4a910df"
down_revision = "a1c4e7d9b312"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "pending_vehicle_services",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("external_response_id", sa.String(length=120), nullable=False),
        sa.Column("car_id", sa.Integer(), nullable=False),
        sa.Column("driver_name", sa.String(length=120), nullable=True),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("service_date", sa.Date(), nullable=False),
        sa.Column("service_km", sa.Integer(), nullable=True),
        sa.Column("cost", sa.Numeric(10, 2), nullable=True),
        sa.Column("invoice_filename", sa.String(length=255), nullable=True),
        sa.Column("payment_filename", sa.String(length=255), nullable=True),
        sa.Column("next_change_date", sa.Date(), nullable=True),
        sa.Column("next_change_km", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("battery_description", sa.String(length=120), nullable=True),
        sa.Column("battery_installed_date", sa.Date(), nullable=True),
        sa.Column("battery_next_change_date", sa.Date(), nullable=True),
        sa.Column("tires_description", sa.String(length=120), nullable=True),
        sa.Column("tires_installed_date", sa.Date(), nullable=True),
        sa.Column("tires_installed_km", sa.Integer(), nullable=True),
        sa.Column("tires_next_change_date", sa.Date(), nullable=True),
        sa.Column("tires_next_change_km", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("submitted_at", sa.DateTime(), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("reviewed_by_user_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["car_id"], ["cars.id"]),
        sa.ForeignKeyConstraint(["reviewed_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("external_response_id"),
    )


def downgrade():
    op.drop_table("pending_vehicle_services")
