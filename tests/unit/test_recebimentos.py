"""Pagamentos parciais, de várias semanas, crédito e atrasados por motorista."""

from datetime import date
from decimal import Decimal

import pytest

import projecao as projecao_module
from importador import conciliar_transacoes, gerar_cobrancas_esperadas
from models import (
    Car, CashSettings, Driver, ExpectedCharge, ImportBatch, RentalAgreement, Transaction,
)
from projecao import calcular_saldo_atual
from recebimentos import desvincular, recebido_por_carro, resumo_devedores


@pytest.fixture()
def contrato(db):
    """Aluguel de R$ 700 toda quarta: 01, 08, 15, 22 e 29/07."""
    car = Car(plate="BRA1A11")
    driver = Driver(name="Joheberth Ramos")
    db.session.add_all([car, driver])
    db.session.flush()
    agreement = RentalAgreement(
        car_id=car.id, driver_id=driver.id, amount=700, frequency="weekly",
        weekday=2, start_date=date(2026, 7, 1),
    )
    db.session.add(agreement)
    db.session.commit()
    gerar_cobrancas_esperadas(until_date=date(2026, 7, 31))
    return agreement


def _pagar(db, valor, dia, descricao="PIX RECEBIDO JOHEBER"):
    batch = ImportBatch(filename="extrato.csv", row_count=1)
    db.session.add(batch)
    db.session.flush()
    transacao = Transaction(
        import_batch_id=batch.id, transaction_date=dia, description=descricao, amount=valor
    )
    db.session.add(transacao)
    db.session.commit()
    conciliar_transacoes(batch_id=batch.id)
    return transacao


def _restantes(agreement):
    return [int(c.restante) for c in sorted(agreement.expected_charges, key=lambda c: c.due_date)]


def test_pagamento_parcial_abate_a_semana_mais_antiga(db, contrato):
    transacao = _pagar(db, 330, date(2026, 7, 10))
    assert _restantes(contrato) == [370, 700, 700, 700, 700]
    assert transacao.status == "matched"
    assert ExpectedCharge.query.filter_by(status="matched").count() == 0


def test_dois_pagamentos_completam_a_mesma_semana(db, contrato):
    _pagar(db, 330, date(2026, 7, 10))
    _pagar(db, 370, date(2026, 7, 11))
    assert _restantes(contrato) == [0, 700, 700, 700, 700]
    assert ExpectedCharge.query.filter_by(due_date=date(2026, 7, 1)).one().status == "matched"


def test_um_pagamento_quita_varias_semanas(db, contrato):
    transacao = _pagar(db, 1600, date(2026, 7, 16))
    assert _restantes(contrato) == [0, 0, 500, 700, 700]
    assert len(transacao.allocations) == 3


def test_sobra_vira_credito_da_proxima_cobranca(db, contrato):
    transacao = _pagar(db, 3800, date(2026, 7, 30))
    assert _restantes(contrato) == [0, 0, 0, 0, 0]
    assert transacao.status == "unmatched"
    assert transacao.restante == 300

    gerar_cobrancas_esperadas(until_date=date(2026, 8, 5))

    assert _restantes(contrato)[-1] == 400
    assert transacao.status == "matched"


def test_valor_com_desconto_em_dia_quita_a_semana_mesmo_com_atraso_anterior(db, contrato):
    contrato.discounted_amount = 650
    db.session.commit()
    _pagar(db, 650, date(2026, 7, 15))
    assert _restantes(contrato) == [700, 700, 0, 700, 700]


def test_pagamento_anterior_ao_contrato_nao_abate_cobranca(db, contrato):
    transacao = _pagar(db, 700, date(2026, 6, 30))
    assert transacao.status == "unmatched"
    assert _restantes(contrato) == [700] * 5


def test_desvincular_reabre_as_cobrancas_e_nao_vincula_de_novo_sozinho(db, contrato):
    transacao = _pagar(db, 1600, date(2026, 7, 16))
    desvincular(transacao)
    db.session.commit()
    gerar_cobrancas_esperadas(until_date=date(2026, 7, 31))

    assert _restantes(contrato) == [700] * 5
    assert transacao.status == "unmatched"
    assert transacao.restante == 1600
    assert ExpectedCharge.query.filter_by(status="matched").count() == 0


def test_resumo_devedores_soma_so_o_que_venceu_e_falta(db, contrato):
    _pagar(db, 1030, date(2026, 7, 16))
    [linha] = resumo_devedores(hoje=date(2026, 7, 22))
    # vencidas antes de 22/07: 08/07 (falta 370) e 15/07 (falta 700)
    assert (linha["driver"], linha["car"]) == (contrato.driver, contrato.car)
    assert linha["aluguel"] == Decimal("1070")
    assert linha["multas"] == 0
    assert linha["cobrancas"] == 2
    assert linha["desde"] == date(2026, 7, 8)
    assert linha["total"] == Decimal("1070")


def test_recebido_conta_o_valor_real_na_data_em_que_entrou(db, contrato):
    _pagar(db, 330, date(2026, 8, 2))  # paga em agosto a semana de 01/07
    assert sum(recebido_por_carro(date(2026, 7, 1), date(2026, 7, 31)).values()) == 0
    assert recebido_por_carro(date(2026, 8, 1), date(2026, 8, 31)) == {contrato.car_id: 330}


def test_saldo_soma_pagamento_parcial(db, contrato, monkeypatch):
    class _DataFixa(date):
        @classmethod
        def today(cls):
            return date(2026, 8, 3)

    monkeypatch.setattr(projecao_module, "date", _DataFixa)
    db.session.add(CashSettings(id=1, saldo_inicial=100, saldo_data=date(2026, 7, 1)))
    db.session.commit()
    _pagar(db, 330, date(2026, 7, 10))
    assert calcular_saldo_atual() == 430


def test_confirmar_manual_apos_parcial_nao_conta_duas_vezes(db, contrato):
    _pagar(db, 330, date(2026, 7, 10))
    cobranca = ExpectedCharge.query.filter_by(due_date=date(2026, 7, 1)).one()
    cobranca.manually_confirmed = True
    cobranca.status = "matched"
    db.session.commit()
    assert recebido_por_carro(date(2026, 7, 1), date(2026, 7, 31)) == {contrato.car_id: 700}
