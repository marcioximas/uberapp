"""Uso dos pagamentos do extrato para quitar cobranças, e totais recebidos/devidos."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from extensions import db
from models import (
    ExpectedCharge,
    Fine,
    PaymentAllocation,
    RentalAgreement,
    Transaction,
    TOLERANCIA_DIAS,
)


def _desconto(transacao, cobranca):
    """Abatimento se o pagamento é exatamente o valor com desconto de uma cobrança intacta."""
    com_desconto = cobranca.agreement.discounted_amount
    if not com_desconto or cobranca.allocations or transacao.restante != com_desconto:
        return Decimal("0")
    return max(Decimal(cobranca.amount_expected) - Decimal(com_desconto), Decimal("0"))


def alocar(transacao, cobranca, origem, com_desconto=False):
    """Usa o que resta do pagamento para quitar a cobrança. Retorna o valor usado.

    O pagamento só vira "matched" quando é usado por inteiro. Não faz commit.
    """
    desconto = _desconto(transacao, cobranca) if com_desconto else Decimal("0")
    valor = min(transacao.restante, cobranca.restante - desconto)
    if valor <= 0:
        return Decimal("0")

    db.session.add(
        PaymentAllocation(
            transaction=transacao, expected_charge=cobranca, amount=valor, discount=desconto
        )
    )
    transacao.matched_car_id = cobranca.agreement.car_id
    transacao.matched_by = origem
    if transacao.restante <= 0:
        transacao.status = "matched"
    if cobranca.restante <= 0:
        cobranca.status = "matched"
    return valor


def _distancia(transacao, cobranca):
    return abs((transacao.transaction_date - cobranca.due_date).days)


def pagar_contrato(transacao, agreement):
    """Quita as cobranças em aberto do contrato, da mais antiga para a mais nova.

    Exceção: um pagamento igual ao valor com desconto, perto do vencimento, quita
    aquela semana por inteiro. O que sobrar fica no pagamento como crédito.
    """
    abertas = sorted(
        (c for c in agreement.expected_charges if c.status != "matched" and c.restante > 0),
        key=lambda c: c.due_date,
    )
    em_dia = [
        c for c in abertas
        if _distancia(transacao, c) <= TOLERANCIA_DIAS and _desconto(transacao, c) > 0
    ]
    if em_dia:
        alocar(
            transacao, min(em_dia, key=lambda c: _distancia(transacao, c)), "auto",
            com_desconto=True,
        )
        return
    for cobranca in abertas:
        if transacao.restante <= 0:
            break
        alocar(transacao, cobranca, "auto")


def aplicar_creditos():
    """Usa sobras de pagamentos já conciliados automaticamente nas cobranças novas.

    Não faz commit.
    """
    creditos = (
        Transaction.query.filter_by(status="unmatched", matched_by="auto")
        .filter(Transaction.amount > 0, Transaction.allocations.any())
        .order_by(Transaction.transaction_date, Transaction.id)
        .all()
    )
    for transacao in creditos:
        pagar_contrato(transacao, transacao.allocations[0].expected_charge.agreement)


def desvincular(transacao):
    """Desfaz todos os vínculos do pagamento e reabre as cobranças. Não faz commit."""
    cobrancas = [a.expected_charge for a in transacao.allocations]
    for alocacao in list(transacao.allocations):
        alocacao.expected_charge.allocations.remove(alocacao)
    transacao.allocations = []
    transacao.status = "unmatched"
    transacao.matched_car_id = None
    transacao.matched_by = None
    for cobranca in cobrancas:
        cobranca.recompute_status()


def recebido_por_carro(inicio, fim):
    """Aluguel recebido por carro entre inicio e fim (inclusive): {car_id: Decimal}.

    Pagamento do extrato conta na data em que entrou. Confirmação manual não tem data
    de entrada, então conta no vencimento.
    """
    total = defaultdict(Decimal)

    alocacoes = (
        PaymentAllocation.query.join(Transaction)
        .filter(Transaction.transaction_date >= inicio, Transaction.transaction_date <= fim)
        .all()
    )
    for a in alocacoes:
        total[a.expected_charge.agreement.car_id] += Decimal(a.amount)

    confirmadas = ExpectedCharge.query.filter(
        ExpectedCharge.status == "matched",
        ExpectedCharge.due_date >= inicio,
        ExpectedCharge.due_date <= fim,
    ).all()
    for c in confirmadas:
        total[c.agreement.car_id] += c.restante

    return total


def resumo_devedores(hoje=None):
    """O que cada motorista deve por carro, do maior para o menor total: aluguel
    vencido e não recebido separado das multas que ele ainda não acertou.

    "caucao" é o saldo da caução com a frota e "falta" é o total já descontado dela.
    É só a conta: o abatimento de verdade é lançado como "Usado" na caução."""
    hoje = hoje or date.today()
    resumo = {}

    def linha_de(driver, car):
        return resumo.setdefault(
            (driver.id, car.id),
            {
                "driver": driver,
                "car": car,
                "encerrado": not any(ag.active and ag.car_id == car.id for ag in driver.rental_agreements),
                "desde": None,
                "cobrancas": 0,
                "aluguel": Decimal("0"),
                "qtd_multas": 0,
                "multas": Decimal("0"),
                "total": Decimal("0"),
            },
        )

    vencidas = (
        ExpectedCharge.query.join(RentalAgreement)
        .filter(ExpectedCharge.status != "matched", ExpectedCharge.due_date < hoje)
        .order_by(ExpectedCharge.due_date)
        .all()
    )
    for c in vencidas:
        linha = linha_de(c.agreement.driver, c.agreement.car)
        linha["desde"] = linha["desde"] or c.due_date
        linha["cobrancas"] += 1
        linha["aluguel"] += c.restante
        linha["total"] += c.restante

    for fine in Fine.query.all():
        if not fine.motorista_deve:
            continue
        linha = linha_de(fine.motorista, fine.car)
        valor = Decimal(fine.valor or 0)
        linha["qtd_multas"] += 1
        linha["multas"] += valor
        linha["total"] += valor

    for (driver_id, car_id), linha in resumo.items():
        contratos = RentalAgreement.query.filter_by(driver_id=driver_id, car_id=car_id)
        linha["caucao"] = sum((ag.caucao_saldo for ag in contratos), Decimal("0"))
        linha["falta"] = max(linha["total"] - linha["caucao"], Decimal("0"))

    return sorted(resumo.values(), key=lambda linha: linha["total"], reverse=True)
