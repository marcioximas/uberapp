"""Geração de ocorrências de contas fixas por carro (RecurringItem -> RecurringOccurrence)."""

from datetime import date

from extensions import db
from models import (
    RecurringItem,
    RecurringOccurrence,
    PartnerContribution,
    PartnerContributionOccurrence,
    SOCIOS,
)
from recorrencia import gerar_datas_vencimento

# Parcelas com vencimento antes desta data foram pagas pelos carros (nunca viram aporte).
CORTE_PAGO_PELOS_CARROS = date(2026, 12, 1)


def gerar_ocorrencias(until_date=None):
    """Gera ocorrências de contas fixas (RecurringItem) e de aportes de sócios ativos, até until_date."""
    until_date = until_date or date.today()

    for item in RecurringItem.query.filter_by(active=True).all():
        fim = item.end_date or until_date
        fim = min(fim, until_date)
        datas = gerar_datas_vencimento(item.start_date, item.frequency, item.weekday, item.day_of_month, fim)
        for due_date in datas:
            existe = RecurringOccurrence.query.filter_by(
                recurring_item_id=item.id, due_date=due_date
            ).first()
            if not existe:
                db.session.add(
                    RecurringOccurrence(
                        recurring_item_id=item.id,
                        due_date=due_date,
                        amount=item.amount,
                        paid_by="Carros" if due_date < CORTE_PAGO_PELOS_CARROS else None,
                    )
                )

    for aporte in PartnerContribution.query.filter_by(active=True).all():
        fim = min(aporte.end_date or until_date, until_date)
        datas = gerar_datas_vencimento(aporte.start_date, "monthly", None, aporte.day_of_month, fim)
        for due_date in datas:
            existe = PartnerContributionOccurrence.query.filter_by(
                contribution_id=aporte.id, due_date=due_date
            ).first()
            if not existe:
                db.session.add(
                    PartnerContributionOccurrence(
                        contribution_id=aporte.id,
                        partner=aporte.partner,
                        due_date=due_date,
                        amount=aporte.amount,
                    )
                )
    db.session.commit()


def sincronizar_aporte_automatico(ocorrencia):
    """Mantém o aporte automático de uma conta fixa em dia com a ocorrência.

    Conta fixa de saída paga por um sócio (pago_por da parcela em SOCIOS) e marcada como paga gera
    um aporte recebido desse sócio, no mesmo valor e data. Em qualquer outro caso
    (pendente, entrada, paga pelos carros), o aporte automático é removido.
    Não faz commit.
    """
    item = ocorrencia.item
    deve_ter_aporte = (
        ocorrencia.status == "paid" and item.type == "expense" and ocorrencia.pago_por in SOCIOS
    )
    aporte = ocorrencia.aporte

    if not deve_ter_aporte:
        if aporte is not None:
            db.session.delete(aporte)
        return

    if aporte is None:
        aporte = PartnerContributionOccurrence(recurring_occurrence=ocorrencia)
        db.session.add(aporte)
    aporte.partner = ocorrencia.pago_por
    aporte.due_date = ocorrencia.due_date
    aporte.amount = ocorrencia.amount
    aporte.status = "received"
    aporte.received_date = ocorrencia.paid_date or date.today()
