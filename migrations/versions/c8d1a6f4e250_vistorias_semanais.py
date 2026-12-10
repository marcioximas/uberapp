"""adiciona historico de vistorias semanais

Revision ID: c8d1a6f4e250
Revises: b7e2c4a910df
Create Date: 2026-10-25 15:25:00

"""
from alembic import op
import sqlalchemy as sa


revision = "c8d1a6f4e250"
down_revision = "b7e2c4a910df"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "weekly_vehicle_inspections",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("external_response_id", sa.String(length=120), nullable=False),
        sa.Column("car_id", sa.Integer(), nullable=False),
        sa.Column("driver_name", sa.String(length=120), nullable=False),
        sa.Column("inspection_date", sa.Date(), nullable=False),
        sa.Column("odometer_km", sa.Integer(), nullable=False),
        sa.Column("next_oil_change_km", sa.Integer(), nullable=False),
        sa.Column("checklist", sa.JSON(), nullable=False),
        sa.Column("safety_issue", sa.Boolean(), nullable=False),
        sa.Column("issue_description", sa.Text(), nullable=True),
        sa.Column("photo_front_filename", sa.String(length=255), nullable=False),
        sa.Column("photo_rear_filename", sa.String(length=255), nullable=False),
        sa.Column("photo_sides_filename", sa.String(length=255), nullable=False),
        sa.Column("photo_dashboard_filename", sa.String(length=255), nullable=False),
        sa.Column("photo_interior_filename", sa.String(length=255), nullable=False),
        sa.Column("photo_oil_sticker_filename", sa.String(length=255), nullable=False),
        sa.Column("declaration_confirmed", sa.Boolean(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["car_id"], ["cars.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("external_response_id"),
    )


def downgrade():
    op.drop_table("weekly_vehicle_inspections")
