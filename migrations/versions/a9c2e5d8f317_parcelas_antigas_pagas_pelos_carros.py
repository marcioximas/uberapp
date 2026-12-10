"""pago por na parcela; parcelas até nov/2026 pagas pelos carros

Revision ID: a9c2e5d8f317
Revises: f1a8d3c6b742
Create Date: 2026-12-10 12:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = "a9c2e5d8f317"
down_revision = "f1a8d3c6b742"
branch_labels = None
depends_on = None

# Lançamentos até o mês anterior à criação desta migration (nov/2026) foram pagos pelos carros.
CORTE = "2026-12-01"


def upgrade():
    op.add_column("recurring_occurrences", sa.Column("paid_by", sa.String(length=20), nullable=True))
    op.execute(
        f"UPDATE recurring_occurrences SET paid_by = 'Carros' WHERE due_date < '{CORTE}'"
    )
    # Remove aportes automáticos que tenham sido gerados para essas parcelas.
    op.execute(
        "DELETE FROM partner_contribution_occurrences WHERE recurring_occurrence_id IN ("
        f"SELECT id FROM recurring_occurrences WHERE due_date < '{CORTE}')"
    )


def downgrade():
    op.drop_column("recurring_occurrences", "paid_by")
