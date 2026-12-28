"""divide pagamentos do extrato entre cobranças

Cria payment_allocations e copia os vínculos que já existem. A coluna antiga
transactions.matched_expected_charge_id deixa de ser usada, mas fica no banco para
permitir voltar à versão anterior; pode ser removida numa migração futura.

Revision ID: c4e9a2b7d385
Revises: b3d8f1a6c274
Create Date: 2026-12-28 11:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = "c4e9a2b7d385"
down_revision = "b3d8f1a6c274"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "payment_allocations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("transaction_id", sa.Integer(), nullable=False),
        sa.Column("expected_charge_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("discount", sa.Numeric(10, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["transaction_id"], ["transactions.id"]),
        sa.ForeignKeyConstraint(["expected_charge_id"], ["expected_charges.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("transaction_id", "expected_charge_id", name="uq_alloc_tx_charge"),
    )
    # O que já estava conciliado continua quitado: a diferença a menor vira abatimento.
    # Saída vinculada por engano a um aluguel entra com valor 0 (dá para desvincular na tela).
    op.execute(
        """
        INSERT INTO payment_allocations
            (transaction_id, expected_charge_id, amount, discount, created_at)
        SELECT t.id, c.id,
            CASE WHEN t.amount <= 0 THEN 0
                 WHEN t.amount > c.amount_expected THEN c.amount_expected
                 ELSE t.amount END,
            CASE WHEN t.amount > 0 AND t.amount < c.amount_expected
                 THEN c.amount_expected - t.amount ELSE 0 END,
            CURRENT_TIMESTAMP
        FROM transactions t
        JOIN expected_charges c ON c.id = t.matched_expected_charge_id
        """
    )


def downgrade():
    op.drop_table("payment_allocations")
