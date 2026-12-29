import io
from datetime import date

from openpyxl import Workbook

from models import (
    Car,
    Driver,
    RentalAgreement,
    ExpectedCharge,
    Transaction,
    ImportBatch,
    RecurringItem,
    RecurringOccurrence,
    AdHocEntry,
    CashSettings,
    PartnerContribution,
    PartnerContributionOccurrence,
)


def _criar_agreement(db, reliability_pct=100):
    car = Car(plate="ABC1D23", model="Onix")
    driver = Driver(name="João Motorista", phone="5511999998888")
    db.session.add_all([car, driver])
    db.session.commit()
    agreement = RentalAgreement(
        car_id=car.id, driver_id=driver.id, amount=400, frequency="weekly",
        weekday=0, start_date=date(2026, 7, 1), reliability_pct=reliability_pct,
    )
    db.session.add(agreement)
    db.session.commit()
    return car, driver, agreement


CSV_BYTES = (
    "Data;Lançamento;Valor\n"
    "08/07/2026;PIX RECEBIDO JOAO;400,00\n"
).encode("utf-8")


def test_upload_csv_imports_and_reconciles(auth_client, db):
    _criar_agreement(db)

    resp = auth_client.post(
        "/financeiro/importar",
        data={"file": (io.BytesIO(CSV_BYTES), "extrato.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    batch = ImportBatch.query.first()
    assert batch is not None
    assert batch.row_count == 1
    transacao = Transaction.query.first()
    assert transacao.status == "matched"


def test_recurring_item_stores_paid_by_and_can_be_updated(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()

    resp = auth_client.post(
        f"/carros/{car.id}/contas-fixas/novo",
        data={
            "name": "Seguro",
            "amount": "250.00",
            "paid_by": "Ximas",
            "type": "expense",
            "frequency": "monthly",
            "day_of_month": "5",
            "start_date": "2026-12-01",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    item = RecurringItem.query.filter_by(name="Seguro").one()
    assert item.paid_by == "Ximas"

    resp = auth_client.post(
        f"/financeiro/contas-fixas/{item.id}/editar",
        data={
            "name": "Seguro",
            "amount": "250.00",
            "paid_by": "Henrique",
            "type": "expense",
            "frequency": "monthly",
            "day_of_month": "5",
            "start_date": "2026-12-01",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(item)
    assert item.paid_by == "Henrique"


def test_upload_planilha_xlsx_imports_and_reconciles(auth_client, db):
    _criar_agreement(db)
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Controle financeiro - julho"])
    sheet.append(["Data", "Descrição", "Valor"])
    sheet.append([date(2026, 7, 8), "Recebimento aluguel", 400])
    arquivo = io.BytesIO()
    workbook.save(arquivo)
    arquivo.seek(0)

    resp = auth_client.post(
        "/financeiro/importar",
        data={"file": (arquivo, "controle-julho.xlsx")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )

    assert resp.status_code == 200
    batch = ImportBatch.query.first()
    assert batch is not None
    assert batch.filename == "controle-julho.xlsx"
    assert batch.row_count == 1
    transacao = Transaction.query.first()
    assert transacao.description == "Recebimento aluguel"
    assert transacao.status == "matched"


def test_conciliacao_lists_charges_and_status_filter(auth_client, db):
    _criar_agreement(db)
    auth_client.get("/financeiro/conciliacao")  # gera as cobranças

    resp = auth_client.get("/financeiro/conciliacao?status=late")
    assert resp.status_code == 200
    for c in ExpectedCharge.query.filter_by(status="late").all():
        assert c.due_date.strftime("%d/%m/%Y").encode() in resp.data


def test_atribuir_transacao_manual(auth_client, db):
    car, driver, agreement = _criar_agreement(db)
    auth_client.get("/financeiro/conciliacao")  # gera as cobranças

    batch = ImportBatch(filename="teste.csv", row_count=1)
    db.session.add(batch)
    db.session.flush()
    transacao = Transaction(
        import_batch_id=batch.id, transaction_date=date(2026, 7, 8),
        description="valor divergente", amount=390,
    )
    db.session.add(transacao)
    db.session.commit()

    cobranca = ExpectedCharge.query.filter_by(rental_agreement_id=agreement.id).order_by(
        ExpectedCharge.due_date
    ).first()

    resp = auth_client.post(
        f"/financeiro/transacoes/{transacao.id}/atribuir",
        data={f"t{transacao.id}-expected_charge_id": str(cobranca.id)},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(transacao)
    assert transacao.status == "matched"
    assert transacao.matched_by == "manual"


def test_ignorar_transacao(auth_client, db):
    batch = ImportBatch(filename="teste.csv", row_count=1)
    db.session.add(batch)
    db.session.flush()
    transacao = Transaction(
        import_batch_id=batch.id, transaction_date=date(2026, 7, 8),
        description="tarifa", amount=-15.9,
    )
    db.session.add(transacao)
    db.session.commit()

    auth_client.post(f"/financeiro/transacoes/{transacao.id}/ignorar", follow_redirects=True)
    db.session.refresh(transacao)
    assert transacao.status == "ignored"


def test_confirmar_manual_e_desfazer(auth_client, db):
    car, driver, agreement = _criar_agreement(db)
    auth_client.get("/financeiro/conciliacao")
    cobranca = ExpectedCharge.query.filter_by(rental_agreement_id=agreement.id).first()

    auth_client.post(f"/financeiro/cobrancas/{cobranca.id}/confirmar-manual", follow_redirects=True)
    db.session.refresh(cobranca)
    assert cobranca.status == "matched"
    assert cobranca.manually_confirmed is True

    auth_client.post(f"/financeiro/cobrancas/{cobranca.id}/desfazer-confirmacao", follow_redirects=True)
    db.session.refresh(cobranca)
    assert cobranca.manually_confirmed is False
    assert cobranca.status != "matched"


def test_notificar_cobranca_sem_config_falha_graciosamente(auth_client, db):
    car, driver, agreement = _criar_agreement(db)
    auth_client.get("/financeiro/conciliacao")
    cobranca = ExpectedCharge.query.filter_by(rental_agreement_id=agreement.id).first()

    resp = auth_client.post(
        f"/financeiro/cobrancas/{cobranca.id}/notificar", follow_redirects=True
    )
    assert resp.status_code == 200
    assert "Não foi possível enviar o WhatsApp".encode() in resp.data


def test_mes_a_mes_shows_rent_and_recurring_item(auth_client, db):
    car, driver, agreement = _criar_agreement(db)
    item = RecurringItem(
        car_id=car.id, name="Prestação financiamento", amount=650, type="expense",
        frequency="monthly", day_of_month=15, start_date=date(2026, 7, 1),
    )
    db.session.add(item)
    db.session.commit()

    resp = auth_client.get("/financeiro/mes-a-mes?ano=2026&mes=7")
    assert resp.status_code == 200
    assert b"Jo\xc3\xa3o Motorista" in resp.data
    assert "Prestação financiamento".encode() in resp.data


def test_confirmar_ocorrencia_toggle(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()
    item = RecurringItem(
        car_id=car.id, name="Seguro", amount=200, type="expense",
        frequency="monthly", day_of_month=1, start_date=date(2026, 7, 1),
    )
    db.session.add(item)
    db.session.commit()
    ocorrencia = RecurringOccurrence(recurring_item_id=item.id, due_date=date(2026, 7, 1), amount=200)
    db.session.add(ocorrencia)
    db.session.commit()

    auth_client.post(f"/financeiro/ocorrencias/{ocorrencia.id}/confirmar", follow_redirects=True)
    db.session.refresh(ocorrencia)
    assert ocorrencia.status == "paid"

    auth_client.post(f"/financeiro/ocorrencias/{ocorrencia.id}/confirmar", follow_redirects=True)
    db.session.refresh(ocorrencia)
    assert ocorrencia.status == "pending"


def test_editar_valor_ocorrencia(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()
    item = RecurringItem(
        car_id=car.id, name="Seguro", amount=200, type="expense",
        frequency="monthly", day_of_month=1, start_date=date(2026, 7, 1),
    )
    db.session.add(item)
    db.session.commit()
    ocorrencia = RecurringOccurrence(recurring_item_id=item.id, due_date=date(2026, 7, 1), amount=200)
    db.session.add(ocorrencia)
    db.session.commit()

    auth_client.post(
        f"/financeiro/ocorrencias/{ocorrencia.id}/valor",
        data={"amount": "250.00"},
        follow_redirects=True,
    )
    db.session.refresh(ocorrencia)
    assert float(ocorrencia.amount) == 250.00


def test_novo_avulso(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()

    auth_client.post(
        "/financeiro/avulsos/novo",
        data={
            "car_id": str(car.id), "type": "expense", "description": "Troca de pneu",
            "amount": "300.00", "entry_date": "2026-08-02",
        },
        follow_redirects=True,
    )
    avulso = AdHocEntry.query.filter_by(car_id=car.id).first()
    assert avulso is not None
    assert avulso.description == "Troca de pneu"


def test_projecao_view_renders(auth_client, db):
    _criar_agreement(db)
    resp = auth_client.get("/financeiro/projecao?meses=6")
    assert resp.status_code == 200
    assert "Projeção de fluxo de caixa".encode() in resp.data


def test_configuracoes_saves_cash_settings(auth_client, db):
    resp = auth_client.post(
        "/financeiro/configuracoes",
        data={"saldo_inicial": "1000.00", "saldo_data": "2026-07-01"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    settings = CashSettings.get()
    assert float(settings.saldo_inicial) == 1000.00


def test_aporte_mensal_socio_gera_ocorrencias_e_entra_no_caixa(auth_client, db):
    from projecao import calcular_saldo_atual

    settings = CashSettings.get()
    settings.saldo_inicial = 0
    settings.saldo_data = date(2026, 1, 1)
    db.session.commit()

    resp = auth_client.post(
        "/financeiro/aportes/novo",
        data={
            "partner": "Henrique",
            "amount": "1000.00",
            "day_of_month": "5",
            "start_date": "2026-10-01",
            "installments": "3",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    aporte = PartnerContribution.query.one()
    assert aporte.partner == "Henrique"
    assert aporte.end_date == date(2026, 12, 5)

    resp = auth_client.get("/financeiro/mes-a-mes?ano=2026&mes=11")
    assert resp.status_code == 200
    assert "Aportes dos sócios" in resp.get_data(as_text=True)

    ocorrencias = PartnerContributionOccurrence.query.order_by(
        PartnerContributionOccurrence.due_date
    ).all()
    assert [o.due_date for o in ocorrencias][:2] == [date(2026, 10, 5), date(2026, 11, 5)]

    nov = ocorrencias[1]
    auth_client.post(f"/financeiro/aportes/ocorrencias/{nov.id}/confirmar")
    assert db.session.get(PartnerContributionOccurrence, nov.id).status == "received"
    assert calcular_saldo_atual() == 1000

    auth_client.post(f"/financeiro/aportes/ocorrencias/{nov.id}/confirmar")
    assert db.session.get(PartnerContributionOccurrence, nov.id).status == "pending"

    resp = auth_client.get("/financeiro/aportes")
    assert resp.status_code == 200
    assert "Henrique" in resp.get_data(as_text=True)


def test_excluir_aporte_com_historico_desativa(auth_client, db):
    aporte = PartnerContribution(
        partner="Ximas", amount=500, day_of_month=10, start_date=date(2026, 1, 1)
    )
    db.session.add(aporte)
    db.session.commit()
    auth_client.get("/financeiro/aportes")  # gera ocorrências
    auth_client.post(f"/financeiro/aportes/{aporte.id}/excluir")
    assert db.session.get(PartnerContribution, aporte.id).active is False


def test_conta_paga_por_socio_vira_aporte_automatico(auth_client, db):
    from projecao import calcular_saldo_atual

    settings = CashSettings.get()
    settings.saldo_inicial = 0
    settings.saldo_data = date(2026, 1, 1)
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()
    item = RecurringItem(
        car_id=car.id, name="Seguro", amount=300, paid_by="Ximas", type="expense",
        frequency="monthly", day_of_month=5, start_date=date(2027, 1, 1),
        end_date=date(2027, 1, 31),
    )
    db.session.add(item)
    db.session.commit()
    auth_client.get("/financeiro/mes-a-mes?ano=2027&mes=1")
    ocorrencia = RecurringOccurrence.query.one()

    auth_client.post(f"/financeiro/ocorrencias/{ocorrencia.id}/confirmar")
    aporte = PartnerContributionOccurrence.query.one()
    assert aporte.partner == "Ximas"
    assert aporte.status == "received"
    assert aporte.amount == 300
    assert aporte.contribution_id is None
    assert calcular_saldo_atual() == 0  # saída do caixa compensada pelo aporte

    auth_client.post(f"/financeiro/ocorrencias/{ocorrencia.id}/valor", data={"amount": "320"})
    assert PartnerContributionOccurrence.query.one().amount == 320

    resp = auth_client.get("/financeiro/mes-a-mes?ano=2027&mes=1")
    assert "Pagou Seguro (ABC1D23)" in resp.get_data(as_text=True)

    auth_client.post(f"/financeiro/ocorrencias/{ocorrencia.id}/confirmar")  # volta a pendente
    assert PartnerContributionOccurrence.query.count() == 0


def test_conta_paga_pelos_carros_nao_gera_aporte(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()
    item = RecurringItem(
        car_id=car.id, name="Rastreador", amount=80, paid_by="Carros", type="expense",
        frequency="monthly", day_of_month=5, start_date=date(2026, 11, 1),
        end_date=date(2026, 11, 30),
    )
    db.session.add(item)
    db.session.commit()
    auth_client.get("/financeiro/mes-a-mes?ano=2026&mes=11")
    ocorrencia = RecurringOccurrence.query.one()
    auth_client.post(f"/financeiro/ocorrencias/{ocorrencia.id}/confirmar")
    assert PartnerContributionOccurrence.query.count() == 0


def test_parcelas_ate_mes_passado_sao_pagas_pelos_carros(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()
    item = RecurringItem(
        car_id=car.id, name="Seguro", amount=300, paid_by="Henrique", type="expense",
        frequency="monthly", day_of_month=5, start_date=date(2026, 11, 1),
        end_date=date(2026, 12, 31),
    )
    db.session.add(item)
    db.session.commit()
    auth_client.get("/financeiro/mes-a-mes?ano=2026&mes=12")
    nov, dez = RecurringOccurrence.query.order_by(RecurringOccurrence.due_date).all()
    assert nov.paid_by == "Carros"  # antes do corte: pago pelos carros
    assert dez.paid_by is None and dez.pago_por == "Henrique"

    auth_client.post(f"/financeiro/ocorrencias/{nov.id}/confirmar")
    auth_client.post(f"/financeiro/ocorrencias/{dez.id}/confirmar")
    aportes = PartnerContributionOccurrence.query.all()
    assert [a.recurring_occurrence_id for a in aportes] == [dez.id]
    assert aportes[0].partner == "Henrique"


def test_conta_fixa_a_pagar_nao_gera_aporte(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()
    resp = auth_client.post(
        f"/carros/{car.id}/contas-fixas/novo",
        data={
            "name": "IPVA", "amount": "900.00", "paid_by": "A pagar", "type": "expense",
            "frequency": "monthly", "day_of_month": "5", "start_date": "2027-01-01",
            "installments": "1",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    item = RecurringItem.query.filter_by(name="IPVA").one()
    assert item.paid_by == "A pagar"

    auth_client.get("/financeiro/mes-a-mes?ano=2027&mes=1")
    ocorrencia = RecurringOccurrence.query.one()
    auth_client.post(f"/financeiro/ocorrencias/{ocorrencia.id}/confirmar")
    assert PartnerContributionOccurrence.query.count() == 0


def _transacao(db, valor, descricao="recebimento"):
    batch = ImportBatch(filename="teste.csv", row_count=1)
    db.session.add(batch)
    db.session.flush()
    transacao = Transaction(
        import_batch_id=batch.id, transaction_date=date(2026, 7, 8),
        description=descricao, amount=valor,
    )
    db.session.add(transacao)
    db.session.commit()
    return transacao


def test_vincular_parcial_mostra_quanto_falta_e_permite_desvincular(auth_client, db):
    car, driver, agreement = _criar_agreement(db)
    auth_client.get("/financeiro/conciliacao")
    transacao = _transacao(db, 150)
    cobranca = ExpectedCharge.query.order_by(ExpectedCharge.due_date).first()

    resp = auth_client.post(
        f"/financeiro/transacoes/{transacao.id}/atribuir",
        data={f"t{transacao.id}-expected_charge_id": str(cobranca.id)},
        follow_redirects=True,
    )
    assert "O que cada motorista deve".encode() in resp.data
    assert "Pago R$ 150.00 · falta R$ 250.00".encode() in resp.data
    db.session.refresh(cobranca)
    assert cobranca.status != "matched"

    auth_client.post(f"/financeiro/transacoes/{transacao.id}/desvincular", follow_redirects=True)
    db.session.refresh(cobranca)
    db.session.refresh(transacao)
    assert cobranca.restante == 400
    assert transacao.status == "unmatched"


def test_nao_vincula_saida_a_um_aluguel(auth_client, db):
    _criar_agreement(db)
    auth_client.get("/financeiro/conciliacao")
    transacao = _transacao(db, -1600, "PIX ENVIADO")
    cobranca = ExpectedCharge.query.first()

    auth_client.post(
        f"/financeiro/transacoes/{transacao.id}/atribuir",
        data={f"t{transacao.id}-expected_charge_id": str(cobranca.id)},
        follow_redirects=True,
    )
    db.session.refresh(transacao)
    assert transacao.status == "unmatched"
    assert transacao.allocations == []
