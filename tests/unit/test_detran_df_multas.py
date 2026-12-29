import pytest

import detran_df
import detran_df_multas
from models import Car, Fine


def _carro(db, plate, **multas):
    car = Car(plate=plate, chassi=f"CHASSI{plate}")
    db.session.add(car)
    db.session.flush()
    for ait, status in multas.items():
        db.session.add(Fine(car_id=car.id, numero_ait=ait, status=status))
    db.session.commit()
    return car


def _consulta(monkeypatch, por_placa):
    def consultar(car, token=None):
        resposta = por_placa[car.plate]
        if isinstance(resposta, Exception):
            raise resposta
        return [{"numero_ait": ait} for ait in resposta]

    monkeypatch.setattr(detran_df, "obter_token_servico", lambda: "token")
    monkeypatch.setattr(detran_df, "consultar_multas_carro", consultar)


def _status(db):
    db.session.expire_all()
    return {f.numero_ait: f.status for f in Fine.query.all()}


def test_multa_que_o_detran_nao_lista_mais_recebe_baixa(app, db, monkeypatch):
    _carro(db, "AAA1A11", A1="pending_review", A2="confirmed", A3="paga", A4="recorrida", A5="confirmed")
    _consulta(monkeypatch, {"AAA1A11": ["A5"]})
    detran_df_multas.processar(app, apply=True)
    assert _status(db) == {
        "A1": "baixada", "A2": "baixada", "A3": "paga", "A4": "recorrida", "A5": "confirmed",
    }


def test_multa_baixada_que_reaparece_volta_para_revisao(app, db, monkeypatch):
    _carro(db, "AAA1A11", A1="baixada")
    _consulta(monkeypatch, {"AAA1A11": ["A1"]})
    detran_df_multas.processar(app, apply=True)
    assert _status(db) == {"A1": "pending_review"}


def test_simulacao_nao_altera_nada(app, db, monkeypatch):
    _carro(db, "AAA1A11", A1="pending_review")
    _consulta(monkeypatch, {"AAA1A11": []})
    detran_df_multas.processar(app)
    assert _status(db) == {"A1": "pending_review"}


def test_falha_em_um_carro_nao_da_baixa_segue_os_demais_e_sai_com_erro(app, db, monkeypatch):
    _carro(db, "AAA1A11", A1="pending_review")
    _carro(db, "BBB2B22")
    _consulta(monkeypatch, {"AAA1A11": detran_df.DetranDFError("fora"), "BBB2B22": ["B1"]})
    with pytest.raises(SystemExit) as saida:
        detran_df_multas.processar(app, apply=True)
    assert saida.value.code == 1
    assert _status(db) == {"A1": "pending_review", "B1": "pending_review"}
