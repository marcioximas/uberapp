import pytest
import requests

import detran_df


class _FakeResponse:
    status_code = 200
    text = '{"access_token": "token"}'

    def json(self):
        return {"access_token": "token"}


class _RespostaWaf:
    status_code = 200
    text = "<html><title>Request Rejected</title></html>"

    def json(self):
        raise ValueError("HTML não é JSON")


def test_obter_token_tenta_novamente_apos_timeout(monkeypatch):
    monkeypatch.setenv("DETRAN_DF_CLIENT_ID", "client")
    monkeypatch.setenv("DETRAN_DF_CLIENT_SECRET", "secret")
    respostas = [requests.Timeout("lento"), _FakeResponse()]
    chamadas = []

    def post(*args, **kwargs):
        chamadas.append((args, kwargs))
        resposta = respostas.pop(0)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta

    monkeypatch.setattr(detran_df.requests, "post", post)
    monkeypatch.setattr(detran_df.time, "sleep", lambda segundos: None)

    assert detran_df.obter_token_servico() == "token"
    assert len(chamadas) == 2


def test_obter_token_tenta_novamente_apos_resposta_html_do_waf(monkeypatch):
    monkeypatch.setenv("DETRAN_DF_CLIENT_ID", "client")
    monkeypatch.setenv("DETRAN_DF_CLIENT_SECRET", "secret")
    respostas = [_RespostaWaf(), _FakeResponse()]
    chamadas = []

    def post(*args, **kwargs):
        chamadas.append((args, kwargs))
        return respostas.pop(0)

    monkeypatch.setattr(detran_df.requests, "post", post)
    monkeypatch.setattr(detran_df.time, "sleep", lambda segundos: None)

    assert detran_df.obter_token_servico() == "token"
    assert len(chamadas) == 2


class _Resposta:
    def __init__(self, dados=None, status_code=200, text=""):
        self.dados, self.status_code, self.text = dados, status_code, text

    def json(self):
        return self.dados


def _fila(monkeypatch, metodo, respostas):
    chamadas = []

    def fake(*args, **kwargs):
        chamadas.append(args)
        resposta = respostas.pop(0)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta

    monkeypatch.setattr(detran_df.requests, metodo, fake)
    monkeypatch.setattr(detran_df.time, "sleep", lambda segundos: None)
    return chamadas


def test_debitos_tenta_novamente_apos_timeout_e_html_do_waf(monkeypatch):
    chamadas = _fila(monkeypatch, "get", [
        requests.Timeout("lento"), _RespostaWaf(), _Resposta({"infracoesVeiculo": []}),
    ])
    assert detran_df.consultar_debitos_por_chassi("CHASSI", "token") == {"infracoesVeiculo": []}
    assert len(chamadas) == 3


@pytest.mark.parametrize("resposta", [requests.Timeout("lento"), _RespostaWaf()])
def test_falha_persistente_explica_o_bloqueio(monkeypatch, resposta):
    _fila(monkeypatch, "get", [resposta] * 3)
    with pytest.raises(detran_df.DetranDFError, match="firewall do Detran-DF"):
        detran_df.consultar_debitos_por_chassi("CHASSI", "token")


def test_erro_4xx_nao_tenta_de_novo(monkeypatch):
    chamadas = _fila(monkeypatch, "get", [_Resposta(status_code=403, text="Forbidden")])
    with pytest.raises(detran_df.DetranDFError, match="HTTP 403"):
        detran_df.consultar_debitos_por_chassi("CHASSI", "token")
    assert len(chamadas) == 1


def test_extrair_multas_sem_o_campo_e_erro_e_nao_lista_vazia():
    assert detran_df.extrair_multas({"infracoesVeiculo": None}) == []
    with pytest.raises(detran_df.DetranDFError):
        detran_df.extrair_multas({"mensagem": "erro"})
