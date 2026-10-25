"""manutencao por veiculo: trocas, bateria e pneus

Revision ID: a1c4e7d9b312
Revises: 2b5d87fdff66
Create Date: 2026-10-25 15:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'a1c4e7d9b312'
down_revision = '2b5d87fdff66'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'vehicle_services',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('car_id', sa.Integer(), nullable=False),
        sa.Column('description', sa.String(length=255), nullable=False),
        sa.Column('service_date', sa.Date(), nullable=False),
        sa.Column('service_km', sa.Integer(), nullable=True),
        sa.Column('cost', sa.Numeric(10, 2), nullable=True),
        sa.Column('invoice_filename', sa.String(length=255), nullable=True),
        sa.Column('payment_filename', sa.String(length=255), nullable=True),
        sa.Column('next_change_date', sa.Date(), nullable=True),
        sa.Column('next_change_km', sa.Integer(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_by_user_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['car_id'], ['cars.id']),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('cars', schema=None) as batch_op:
        batch_op.add_column(sa.Column('battery_description', sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column('battery_installed_date', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('battery_next_change_date', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('tires_description', sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column('tires_installed_date', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('tires_installed_km', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('tires_next_change_date', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('tires_next_change_km', sa.Integer(), nullable=True))


def downgrade():
    with op.batch_alter_table('cars', schema=None) as batch_op:
        batch_op.drop_column('tires_next_change_km')
        batch_op.drop_column('tires_next_change_date')
        batch_op.drop_column('tires_installed_km')
        batch_op.drop_column('tires_installed_date')
        batch_op.drop_column('tires_description')
        batch_op.drop_column('battery_next_change_date')
        batch_op.drop_column('battery_installed_date')
        batch_op.drop_column('battery_description')
    op.drop_table('vehicle_services')
