from datetime import date, timedelta

from importador import gerar_cobrancas_esperadas
from models import Car, Driver, RentalAgreement, ExpectedCharge, ImportBatch, PaymentAllocation, Transaction


def test_create_car(auth_client, db):
    resp = auth_client.post(
        "/carros/novo",
        data={"plate": "abc1d23", "model": "Onix", "year": "2022"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    car = Car.query.filter_by(plate="ABC1D23").first()
    assert car is not None
    assert car.model == "Onix"


def test_create_car_rejects_duplicate_plate(auth_client, db):
    db.session.add(Car(plate="ABC1D23", model="Onix"))
    db.session.commit()

    resp = auth_client.post(
        "/carros/novo",
        data={"plate": "ABC1D23", "model": "Outro", "year": "2020"},
        follow_redirects=True,
    )
    assert "Já existe um carro com essa placa".encode() in resp.data
    assert Car.query.filter_by(plate="ABC1D23").count() == 1


def test_edit_car(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()

    auth_client.post(
        f"/carros/{car.id}/editar",
        data={
            "plate": "ABC1D23",
            "model": "Onix Turbo",
            "year": "2023",
            "current_km": "65432.5",
        },
        follow_redirects=True,
    )
    db.session.refresh(car)
    assert car.model == "Onix Turbo"
    assert car.year == 2023
    assert car.current_km == 65432.5


def test_edit_car_rejects_negative_current_km(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix", current_km=12345)
    db.session.add(car)
    db.session.commit()

    resp = auth_client.post(
        f"/carros/{car.id}/editar",
        data={"plate": "ABC1D23", "current_km": "-1"},
    )

    assert resp.status_code == 200
    db.session.refresh(car)
    assert car.current_km == 12345


def test_deactivate_car(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()

    auth_client.post(f"/carros/{car.id}/desativar", follow_redirects=True)
    db.session.refresh(car)
    assert car.active is False


def test_car_detail_renders(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()

    resp = auth_client.get(f"/carros/{car.id}")
    assert resp.status_code == 200
    assert b"ABC1D23" in resp.data


def test_create_driver(auth_client, db):
    auth_client.post(
        "/motoristas/novo",
        data={"name": "João Motorista", "phone": "5511999998888", "document": "12345678900"},
        follow_redirects=True,
    )
    driver = Driver.query.filter_by(name="João Motorista").first()
    assert driver is not None
    assert driver.phone == "5511999998888"


def test_deactivate_driver(auth_client, db):
    driver = Driver(name="João")
    db.session.add(driver)
    db.session.commit()

    auth_client.post(f"/motoristas/{driver.id}/desativar", follow_redirects=True)
    db.session.refresh(driver)
    assert driver.active is False


def test_create_agreement_generates_expected_charges(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    driver = Driver(name="João")
    db.session.add_all([car, driver])
    db.session.commit()

    auth_client.post(
        f"/carros/{car.id}/contrato/novo",
        data={
            "driver_id": str(driver.id),
            "amount": "400.00",
            "frequency": "weekly",
            "weekday": "0",
            "start_date": "2026-07-01",
            "reliability_pct": "100",
        },
        follow_redirects=True,
    )
    agreement = RentalAgreement.query.filter_by(car_id=car.id).first()
    assert agreement is not None
    assert agreement.driver_id == driver.id
    assert agreement.active is True

    # a tela de conciliação gera as cobranças esperadas sob demanda
    auth_client.get("/financeiro/conciliacao")
    assert ExpectedCharge.query.filter_by(rental_agreement_id=agreement.id).count() > 0


def test_new_agreement_closes_previous_one_for_same_car(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    driver1 = Driver(name="Motorista 1")
    driver2 = Driver(name="Motorista 2")
    db.session.add_all([car, driver1, driver2])
    db.session.commit()

    agreement1 = RentalAgreement(
        car_id=car.id, driver_id=driver1.id, amount=400, frequency="weekly",
        weekday=0, start_date=date(2026, 1, 1),
    )
    db.session.add(agreement1)
    db.session.commit()

    auth_client.post(
        f"/carros/{car.id}/contrato/novo",
        data={
            "driver_id": str(driver2.id),
            "amount": "450.00",
            "frequency": "weekly",
            "weekday": "0",
            "start_date": "2026-08-01",
            "reliability_pct": "100",
        },
        follow_redirects=True,
    )

    db.session.refresh(agreement1)
    assert agreement1.active is False
    assert agreement1.end_date is not None

    current = car.current_agreement
    assert current.driver_id == driver2.id


def test_end_agreement(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    driver = Driver(name="João")
    db.session.add_all([car, driver])
    db.session.commit()
    agreement = RentalAgreement(
        car_id=car.id, driver_id=driver.id, amount=400, frequency="weekly",
        weekday=0, start_date=date(2026, 1, 1),
    )
    db.session.add(agreement)
    db.session.commit()

    auth_client.post(f"/contratos/{agreement.id}/encerrar", follow_redirects=True)
    db.session.refresh(agreement)
    assert agreement.active is False
    assert agreement.end_date == date.today()


def _contrato_com_cobrancas(db, plate="ABC1D23"):
    """Contrato iniciado há 14 dias, com cobranças geradas até 28 dias à frente."""
    hoje = date.today()
    car = Car(plate=plate, model="Onix")
    driver = Driver(name="João")
    db.session.add_all([car, driver])
    db.session.commit()
    inicio = hoje - timedelta(days=14)
    agreement = RentalAgreement(
        car_id=car.id, driver_id=driver.id, amount=400, frequency="weekly",
        weekday=inicio.weekday(), start_date=inicio,
    )
    db.session.add(agreement)
    db.session.commit()
    gerar_cobrancas_esperadas(until_date=hoje + timedelta(days=28))
    return agreement


def _vencimentos(agreement):
    cobrancas = ExpectedCharge.query.filter_by(rental_agreement_id=agreement.id)
    return sorted(c.due_date for c in cobrancas)


def test_end_agreement_cancels_future_charges_and_keeps_past_ones(auth_client, db):
    agreement = _contrato_com_cobrancas(db)
    hoje = date.today()
    assert len(_vencimentos(agreement)) == 7

    auth_client.post(f"/contratos/{agreement.id}/encerrar", follow_redirects=True)

    esperado = [hoje - timedelta(days=14), hoje - timedelta(days=7), hoje]
    assert _vencimentos(agreement) == esperado


def test_end_agreement_keeps_future_charge_already_paid(auth_client, db):
    agreement = _contrato_com_cobrancas(db)
    hoje = date.today()
    paga_manual = ExpectedCharge.query.filter_by(due_date=hoje + timedelta(days=7)).one()
    paga_manual.manually_confirmed = True
    paga_manual.status = "matched"
    paga_extrato = ExpectedCharge.query.filter_by(due_date=hoje + timedelta(days=14)).one()
    batch = ImportBatch(filename="extrato.csv")
    db.session.add(batch)
    db.session.flush()
    db.session.add(
        Transaction(
            import_batch_id=batch.id, transaction_date=hoje, amount=400,
            status="matched",
            allocations=[PaymentAllocation(expected_charge=paga_extrato, amount=400)],
        )
    )
    db.session.commit()

    auth_client.post(f"/contratos/{agreement.id}/encerrar", follow_redirects=True)

    futuras = [d for d in _vencimentos(agreement) if d > hoje]
    assert futuras == [hoje + timedelta(days=7), hoje + timedelta(days=14)]


def test_new_agreement_cancels_future_charges_of_previous_driver(auth_client, db):
    antigo = _contrato_com_cobrancas(db)
    novo_motorista = Driver(name="Maria")
    db.session.add(novo_motorista)
    db.session.commit()

    auth_client.post(
        f"/carros/{antigo.car_id}/contrato/novo",
        data={
            "driver_id": str(novo_motorista.id),
            "amount": "450.00",
            "frequency": "weekly",
            "weekday": "0",
            "start_date": date.today().isoformat(),
            "reliability_pct": "100",
        },
        follow_redirects=True,
    )

    assert max(_vencimentos(antigo)) == date.today()


def test_month_view_cleans_future_charges_of_agreement_already_ended(auth_client, db):
    """Contratos encerrados antes da correção são limpos ao abrir o mês a mês."""
    encerrado = _contrato_com_cobrancas(db, plate="OLD1A11")
    ativo = _contrato_com_cobrancas(db, plate="NEW1A11")
    encerrado.active = False
    encerrado.end_date = date.today()
    db.session.commit()

    auth_client.get("/financeiro/mes-a-mes")

    assert max(_vencimentos(encerrado)) == date.today()
    assert max(_vencimentos(ativo)) >= date.today() + timedelta(days=28)


def test_driver_payer_names_can_be_created_and_edited(auth_client, db):
    auth_client.post(
        "/motoristas/novo",
        data={"name": "Janderson", "payer_names": "Mardhory"},
        follow_redirects=True,
    )
    driver = Driver.query.filter_by(name="Janderson").one()
    assert driver.payer_names == "Mardhory"

    auth_client.post(
        f"/motoristas/{driver.id}/editar",
        data={"name": "Janderson", "payer_names": "Mardhory Cruz, 64.676"},
        follow_redirects=True,
    )
    db.session.refresh(driver)
    assert driver.payer_names == "Mardhory Cruz, 64.676"
    assert b"Mardhory Cruz, 64.676" in auth_client.get(f"/motoristas/{driver.id}").data


def _editar_contrato(auth_client, agreement, **mudancas):
    dados = {
        "driver_id": str(agreement.driver_id),
        "amount": "400.00",
        "frequency": "weekly",
        "weekday": str(agreement.weekday),
        "start_date": agreement.start_date.isoformat(),
        "reliability_pct": "100",
    }
    dados.update(mudancas)
    return auth_client.post(
        f"/contratos/{agreement.id}/editar", data=dados, follow_redirects=True
    )


def test_edit_agreement_with_past_end_date_removes_unpaid_charges_after_it(auth_client, db):
    agreement = _contrato_com_cobrancas(db)
    fim = date.today() - timedelta(days=10)

    _editar_contrato(auth_client, agreement, end_date=fim.isoformat())

    db.session.refresh(agreement)
    assert agreement.active is False
    assert agreement.end_date == fim
    assert _vencimentos(agreement) == [date.today() - timedelta(days=14)]


def test_edit_agreement_end_date_can_be_corrected_after_ended(auth_client, db):
    agreement = _contrato_com_cobrancas(db)
    auth_client.post(f"/contratos/{agreement.id}/encerrar", follow_redirects=True)
    fim = date.today() - timedelta(days=10)

    _editar_contrato(auth_client, agreement, end_date=fim.isoformat())

    db.session.refresh(agreement)
    assert agreement.end_date == fim
    assert len(_vencimentos(agreement)) == 1


def test_edit_agreement_rejects_invalid_end_dates(auth_client, db):
    agreement = _contrato_com_cobrancas(db)
    for fim in (date.today() + timedelta(days=1), agreement.start_date - timedelta(days=1)):
        _editar_contrato(auth_client, agreement, end_date=fim.isoformat())
        db.session.refresh(agreement)
        assert agreement.active is True
        assert agreement.end_date is None
    assert len(_vencimentos(agreement)) == 7


def test_edit_agreement_later_start_removes_unpaid_charges_before_it(auth_client, db):
    agreement = _contrato_com_cobrancas(db)
    hoje = date.today()
    paga = ExpectedCharge.query.filter_by(due_date=hoje - timedelta(days=14)).one()
    paga.manually_confirmed = True
    paga.status = "matched"
    db.session.commit()

    resp = _editar_contrato(auth_client, agreement, start_date=hoje.isoformat())

    assert _vencimentos(agreement)[:2] == [hoje - timedelta(days=14), hoje]
    assert "1 cobrança(s) sem pagamento fora da vigência".encode() in resp.data


def test_driver_detail_links_to_edit_agreement(auth_client, db):
    agreement = _contrato_com_cobrancas(db)
    resp = auth_client.get(f"/motoristas/{agreement.driver_id}")
    assert f"/contratos/{agreement.id}/editar".encode() in resp.data


def test_valid_until_removes_unpaid_charges_after_it_and_stops_generation(auth_client, db):
    agreement = _contrato_com_cobrancas(db)
    validade = date.today() + timedelta(days=7)

    _editar_contrato(auth_client, agreement, valid_until=validade.isoformat())
    gerar_cobrancas_esperadas(until_date=date.today() + timedelta(days=60))

    db.session.refresh(agreement)
    assert agreement.active is True
    assert agreement.valid_until == validade
    assert max(_vencimentos(agreement)) == validade


def test_renewing_agreement_generates_charges_again(auth_client, db):
    agreement = _contrato_com_cobrancas(db)
    hoje = date.today()
    _editar_contrato(auth_client, agreement, valid_until=hoje.isoformat())
    _editar_contrato(auth_client, agreement, valid_until=(hoje + timedelta(days=21)).isoformat())

    gerar_cobrancas_esperadas(until_date=hoje + timedelta(days=60))

    assert max(_vencimentos(agreement)) == hoje + timedelta(days=21)


def test_valid_until_before_start_is_rejected(auth_client, db):
    agreement = _contrato_com_cobrancas(db)
    antes = agreement.start_date - timedelta(days=1)
    _editar_contrato(auth_client, agreement, valid_until=antes.isoformat())
    db.session.refresh(agreement)
    assert agreement.valid_until is None


def test_expiring_agreement_shows_warning(auth_client, db):
    agreement = _contrato_com_cobrancas(db)
    aviso = "O sistema não gera cobrança depois dessa data".encode()
    hoje = date.today()

    for dias, aparece in [(60, False), (10, True), (-1, True)]:
        agreement.valid_until = hoje + timedelta(days=dias)
        db.session.commit()
        assert (aviso in auth_client.get("/").data) is aparece
        assert (aviso in auth_client.get("/financeiro/conciliacao").data) is aparece


def test_conciliacao_hides_far_future_charges_by_default(auth_client, db):
    _contrato_com_cobrancas(db)
    longe = (date.today() + timedelta(days=28)).strftime("%d/%m/%Y").encode()

    assert longe not in auth_client.get("/financeiro/conciliacao").data
    assert longe in auth_client.get("/financeiro/conciliacao?futuras=1").data
