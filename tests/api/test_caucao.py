from datetime import date
from decimal import Decimal

import pytest

from models import Car, DepositEntry, Driver, Fine, RentalAgreement
from recebimentos import resumo_devedores


@pytest.fixture()
def contrato(db):
    car, driver = Car(plate="ABC1D23"), Driver(name="Motorista")
    db.session.add_all([car, driver])
    db.session.flush()
    ag = RentalAgreement(car_id=car.id, driver_id=driver.id, amount=550, frequency="weekly",
                         weekday=2, start_date=date(2026, 3, 25), deposit_amount=1500)
    db.session.add(ag)
    db.session.commit()
    return ag


def _lancar(client, ag, kind, amount, referencia=""):
    return client.post(
        f"/contratos/{ag.id}/caucao",
        data={"entry_date": "2026-03-25", "kind": kind, "amount": amount, "reference": referencia},
        follow_redirects=True,
    ).data.decode()


def test_caucao_paga_e_usada_mostra_saldo_e_comprovante(auth_client, contrato):
    _lancar(auth_client, contrato, "received", "1500", "PIX 25/03, extrato")
    html = _lancar(auth_client, contrato, "used", "1100", "2 semanas de aluguel")
    assert contrato.caucao_saldo == 400
    assert contrato.caucao_falta == 0
    for texto in ("R$ 400.00", "PIX 25/03, extrato", "2 semanas de aluguel"):
        assert texto in html


def test_pagamento_parcial_mostra_quanto_falta(auth_client, contrato):
    _lancar(auth_client, contrato, "received", "1250")
    assert contrato.caucao_falta == 250


@pytest.mark.parametrize("kind", ["used", "returned"])
def test_nao_usa_nem_devolve_mais_que_o_saldo(auth_client, contrato, kind):
    _lancar(auth_client, contrato, "received", "400")
    assert "O saldo é de R$ 400.00" in _lancar(auth_client, contrato, kind, "400.01")
    assert contrato.caucao_saldo == 400


@pytest.mark.parametrize("valor", ["", "0", "-10", "abc"])
def test_valor_invalido_nao_grava(auth_client, contrato, valor):
    assert "Caução não lançada" in _lancar(auth_client, contrato, "received", valor)
    assert DepositEntry.query.count() == 0


def test_excluir_nao_deixa_saldo_negativo(auth_client, contrato):
    _lancar(auth_client, contrato, "received", "1500")
    _lancar(auth_client, contrato, "used", "1100")
    pago, usado = contrato.deposit_entries
    auth_client.post(f"/caucao/{pago.id}/excluir")
    assert DepositEntry.query.count() == 2
    auth_client.post(f"/caucao/{usado.id}/excluir")
    auth_client.post(f"/caucao/{pago.id}/excluir")
    assert DepositEntry.query.count() == 0


def test_editar_contrato_grava_a_caucao(auth_client, db, contrato):
    auth_client.post(f"/contratos/{contrato.id}/editar", data={
        "driver_id": contrato.driver_id, "amount": "550", "frequency": "weekly", "weekday": "2",
        "start_date": "2026-03-25", "deposit_amount": "2000", "reliability_pct": "100",
    })
    db.session.refresh(contrato)
    assert contrato.deposit_amount == Decimal("2000")


@pytest.mark.parametrize("multa, falta", [("2335.46", "835.46"), ("130.16", "0")])
def test_divida_mostra_o_que_falta_depois_da_caucao(auth_client, db, contrato, multa, falta):
    db.session.add(Fine(car_id=contrato.car_id, numero_ait="AIT1", extracted_valor=Decimal(multa),
                        extracted_data_infracao=date(2026, 12, 2)))
    _lancar(auth_client, contrato, "received", "1500")
    [linha] = resumo_devedores()
    assert (linha["total"], linha["caucao"], linha["falta"]) == (Decimal(multa), 1500, Decimal(falta))
    for url in ("/financeiro/conciliacao", f"/motoristas/{contrato.driver_id}"):
        assert "Falta após caução" in auth_client.get(url).data.decode()
