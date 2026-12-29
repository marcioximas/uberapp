from datetime import date, timedelta
from decimal import Decimal

import pytest

from models import Car, Driver, Fine, RentalAgreement
from recebimentos import resumo_devedores

TROCA = date(2026, 11, 23)


@pytest.fixture()
def frota(db):
    car = Car(plate="ABC1D23")
    antigo, atual = Driver(name="Antigo", active=False), Driver(name="Atual")
    db.session.add_all([car, antigo, atual])
    db.session.flush()
    db.session.add_all([
        RentalAgreement(car_id=car.id, driver_id=antigo.id, amount=700, frequency="weekly", weekday=2,
                        start_date=date(2026, 9, 8), end_date=TROCA, active=False),
        RentalAgreement(car_id=car.id, driver_id=atual.id, amount=700, frequency="weekly", weekday=2,
                        start_date=TROCA + timedelta(days=9)),
    ])
    db.session.commit()
    return car, antigo, atual


def _multa(db, car, dia, **campos):
    fine = Fine(car_id=car.id, numero_ait=f"AIT{Fine.query.count()}", extracted_valor=Decimal("130.16"),
                extracted_data_infracao=dia, **campos)
    db.session.add(fine)
    db.session.commit()
    return fine


@pytest.mark.parametrize("dia, nome", [
    (date(2026, 9, 7), None),
    (date(2026, 9, 8), "Antigo"),
    (TROCA, "Antigo"),
    (TROCA + timedelta(days=1), None),
    (date(2026, 12, 2), "Atual"),
    (None, None),
])
def test_motorista_pela_data_da_infracao(db, frota, dia, nome):
    fine = _multa(db, frota[0], dia)
    assert (fine.motorista.name if fine.motorista else None) == nome


def test_no_dia_da_troca_vale_o_contrato_mais_novo(db, frota):
    car, _, atual = frota
    atual.rental_agreements[0].start_date = TROCA
    assert _multa(db, car, TROCA).motorista is atual


def test_multas_ficam_separadas_do_aluguel(db, frota):
    car, _, atual = frota
    _multa(db, car, date(2026, 12, 2))
    _multa(db, car, date(2026, 12, 4), confirmed_valor=100)
    _multa(db, car, date(2026, 12, 4), status="rejected")
    _multa(db, car, date(2026, 12, 4), status="recorrida")
    _multa(db, car, date(2026, 6, 1))
    [linha] = resumo_devedores()
    assert linha["driver"] is atual
    assert (linha["aluguel"], linha["multas"], linha["qtd_multas"]) == (0, Decimal("230.16"), 2)
    assert linha["total"] == Decimal("230.16")


@pytest.mark.parametrize("status", ["paga", "baixada"])
def test_multa_quitada_no_detran_continua_devida_ate_o_motorista_acertar(auth_client, db, frota, status):
    fine = _multa(db, frota[0], date(2026, 12, 2), status=status)
    assert fine.numero_ait.encode() in auth_client.get("/multas/").data
    auth_client.post(f"/multas/{fine.id}/motorista-acertou")
    assert resumo_devedores() == []
    assert fine.status == status
    auth_client.get("/multas/")  # consome o aviso, que cita o AIT
    assert fine.numero_ait.encode() not in auth_client.get("/multas/").data
    auth_client.post(f"/multas/{fine.id}/motorista-acertou")
    assert len(resumo_devedores()) == 1


def test_revisar_troca_o_motorista_e_volta_ao_do_contrato(auth_client, db, frota):
    car, antigo, atual = frota
    fine = _multa(db, car, date(2026, 12, 2))
    url = f"/multas/{fine.id}/revisar"
    auth_client.post(url, data={"confirmed_valor": "130.16", "driver_id": antigo.id})
    assert fine.motorista is antigo
    auth_client.post(url, data={"confirmed_valor": "130.16", "driver_id": 0})
    assert fine.motorista is atual


def test_telas_mostram_aluguel_e_multas(auth_client, db, frota):
    car, _, atual = frota
    _multa(db, car, date(2026, 12, 2))
    for url in ("/financeiro/conciliacao", f"/motoristas/{atual.id}"):
        html = auth_client.get(url).data.decode()
        assert "Aluguel atrasado" in html
        assert "130.16" in html
