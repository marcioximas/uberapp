"""Conciliação automática identificando o motorista pelo pagador do extrato."""

from datetime import date

import pytest

from identificacao import identificar_motoristas, tem_nome_de_pagador
from importador import conciliar_transacoes, gerar_cobrancas_esperadas
from models import Car, Driver, ExpectedCharge, ImportBatch, RentalAgreement, Transaction


@pytest.fixture()
def frota(db):
    """Dois motoristas com o mesmo valor e um que paga pela conta de outra pessoa."""
    dados = [
        ("VOY1A11", "Arthur Farias da Silva", "111.222.333-44", None, 550, "weekly", 0, None),
        ("GOL1A11", "Mauricio Carvalho Freire", None, None, 550, "weekly", 2, None),
        ("CIN1A11", "Janderson", None, "Mardhory Cruz Almeida, 64.676", 2400, "monthly", None, 10),
    ]
    motoristas = {}
    for placa, nome, cpf, pagadores, valor, frequencia, dia_semana, dia_mes in dados:
        car = Car(plate=placa)
        driver = Driver(name=nome, document=cpf, payer_names=pagadores)
        db.session.add_all([car, driver])
        db.session.flush()
        db.session.add(
            RentalAgreement(
                car_id=car.id, driver_id=driver.id, amount=valor, frequency=frequencia,
                weekday=dia_semana, day_of_month=dia_mes, start_date=date(2026, 7, 1),
            )
        )
        motoristas[nome.split()[0]] = driver
    db.session.commit()
    gerar_cobrancas_esperadas(until_date=date(2026, 7, 31))
    return motoristas


def _conciliar(db, descricao, valor, dia, raw_row=None):
    batch = ImportBatch(filename="extrato.csv", row_count=1)
    db.session.add(batch)
    db.session.flush()
    transacao = Transaction(
        import_batch_id=batch.id, transaction_date=dia, description=descricao,
        amount=valor, raw_row=raw_row,
    )
    db.session.add(transacao)
    db.session.commit()
    conciliar_transacoes(batch_id=batch.id)
    db.session.refresh(transacao)
    return transacao


@pytest.mark.parametrize(
    "descricao, raw_row, esperado",
    [
        ("PIX RECEBIDO ARTHUR 14/12", None, "Arthur"),
        ("PIX RECEBIDO MAURICI21/12", None, "Mauricio"),
        ("PIX RECEBIDO", "14/12/2026;PIX RECEBIDO;111.222.333-44;550,00", "Arthur"),
        ("PIX RECEBIDO", "21/12/2026;PIX RECEBIDO;MAURÍCIO CARVALHO FREIRE;550,00", "Mauricio"),
        ("PIX RECEBIDO MARDHOR10/12", None, "Janderson"),
        ("PIX RECEBIDO 64.676.10/12", None, "Janderson"),
    ],
)
def test_identifica_motorista(db, frota, descricao, raw_row, esperado):
    transacao = Transaction(description=descricao, raw_row=raw_row)
    assert identificar_motoristas(transacao, Driver.query.all()) == [frota[esperado]]


def test_cpf_tem_prioridade_sobre_o_nome(db, frota):
    transacao = Transaction(
        description="PIX RECEBIDO MAURICI21/12", raw_row="PIX RECEBIDO;11122233344;550,00"
    )
    assert identificar_motoristas(transacao, Driver.query.all()) == [frota["Arthur"]]


@pytest.mark.parametrize(
    "descricao, esperado",
    [
        ("PIX RECEBIDO KALYSON30/08", True),
        ("PIX RECEBIDO 64.676.10/12", True),
        ("PIX RECEBIDO", False),
        ("PIX RECEBIDO 14/12", False),
        ("Recebimento aluguel", False),
        (None, False),
    ],
)
def test_tem_nome_de_pagador(descricao, esperado):
    assert tem_nome_de_pagador(Transaction(description=descricao)) is esperado


def test_mesmo_valor_vai_para_o_carro_de_quem_pagou(db, frota):
    # 14/07 fica a 1 dia do vencimento do Voyage (13/07) e do Gol (15/07)
    do_mauricio = _conciliar(db, "PIX RECEBIDO MAURICI14/07", 550, date(2026, 7, 14))
    do_arthur = _conciliar(db, "PIX RECEBIDO ARTHUR 14/07", 550, date(2026, 7, 14))

    assert do_mauricio.matched_car.plate == "GOL1A11"
    assert do_arthur.matched_car.plate == "VOY1A11"


def test_nome_vence_a_data_mais_proxima(db, frota):
    # 13/07 é o vencimento do Voyage, mas quem pagou foi o motorista do Gol
    transacao = _conciliar(db, "PIX RECEBIDO MAURICI13/07", 550, date(2026, 7, 13))
    assert transacao.matched_car.plate == "GOL1A11"


def test_pagador_alternativo_concilia_com_o_motorista(db, frota):
    transacao = _conciliar(db, "PIX RECEBIDO MARDHOR10/07", 2400, date(2026, 7, 10))
    assert transacao.matched_car.plate == "CIN1A11"


def test_pagador_desconhecido_fica_para_vincular_manualmente(db, frota):
    transacao = _conciliar(db, "PIX RECEBIDO KALYSON13/07", 550, date(2026, 7, 13))
    assert transacao.status == "unmatched"
    assert ExpectedCharge.query.filter_by(status="matched").count() == 0


def test_sem_nome_e_mais_de_um_contrato_possivel_nao_adivinha(db, frota):
    transacao = _conciliar(db, "Recebimento aluguel", 550, date(2026, 7, 13))
    assert transacao.status == "unmatched"


def test_sem_nome_e_um_so_contrato_possivel_concilia(db, frota):
    transacao = _conciliar(db, "Recebimento aluguel", 2400, date(2026, 7, 10))
    assert transacao.matched_car.plate == "CIN1A11"
