from datetime import datetime, timedelta, timezone

import relatorio_gps as rg


CARRO_CFG = {'placa': 'FJU-4E83', 'apelido': 'HB20S', 'device_id': 7837}


def _historico(distancia='327.85 km', move='5h 40min', vel='140 km/h'):
    # Recorte do JSON real de /api/get_history (só os campos usados).
    return {
        'top_speed': vel,
        'distance_sum': distancia,
        'move_duration': move,
        'stop_duration': '11h 26min',
        'hodometro': {'inicio': 933.2, 'fim': 961.5, 'total': 1157.9, 'pendente': False},
        'device': {'id': 7837, 'fuel_price': ''},
    }


class TestParsearHistorico:
    def _parse(self, historico):
        return rg.parsear_historico(historico, CARRO_CFG,
                                    '2026-12-13 08:00', '2026-12-14 08:00')

    def test_placa_e_apelido_vem_da_configuracao(self):
        dados = self._parse(_historico())
        assert dados['placa'] == 'FJU-4E83'
        assert dados['apelido'] == 'HB20S'

    def test_km_com_ponto_decimal(self):
        assert self._parse(_historico(distancia='327.85 km'))['km_rodados'] == 327.85

    def test_km_zero_quando_carro_parado(self):
        dados = self._parse(_historico(distancia='0.00 km', move='0min', vel='0 km/h'))
        assert dados['km_rodados'] == 0.0
        assert dados['tempo_em_movimento_minutos'] == 0
        assert dados['velocidade_maxima'] == 0.0

    def test_velocidade_maxima_extraida(self):
        assert self._parse(_historico(vel='140 km/h'))['velocidade_maxima'] == 140.0

    def test_tempo_em_movimento_convertido_em_minutos(self):
        assert self._parse(_historico(move='5h 40min'))['tempo_em_movimento_minutos'] == 340

    def test_tempo_so_em_minutos(self):
        assert self._parse(_historico(move='59min'))['tempo_em_movimento_minutos'] == 59

    def test_periodo_e_a_janela_pedida(self):
        dados = self._parse(_historico())
        assert dados['periodo_inicio'] == '2026-12-13 08:00'
        assert dados['periodo_fim'] == '2026-12-14 08:00'

    def test_retorna_none_sem_distance_sum(self):
        assert self._parse({'message': ''}) is None

    def test_retorna_none_se_nao_for_dict(self):
        assert self._parse([]) is None


class TestPeriodoUltimas24h:
    def test_intervalo_tem_exatamente_24_horas(self):
        inicio_str, fim_str = rg.periodo_ultimas_24h()
        fmt = '%Y-%m-%d %H:%M'
        inicio = datetime.strptime(inicio_str, fmt)
        fim = datetime.strptime(fim_str, fmt)
        assert fim - inicio == timedelta(hours=24)

    def test_fim_e_proximo_do_agora(self):
        _, fim_str = rg.periodo_ultimas_24h()
        fim = datetime.strptime(fim_str, '%Y-%m-%d %H:%M')
        agora_utc_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        # Compara sem timezone: só garante que não está grosseiramente errado
        # (fim está em horário de Brasília, agora_utc está em UTC).
        assert abs((agora_utc_naive - fim).total_seconds()) < 6 * 3600


class TestDividirEmJanelasDiarias:
    def test_janela_de_24h_fica_inteira(self):
        assert rg.dividir_em_janelas_diarias('2026-12-20 08:00', '2026-12-21 08:00') == [
            ('2026-12-20 08:00', '2026-12-21 08:00'),
        ]

    def test_janela_curta_fica_inteira(self):
        assert rg.dividir_em_janelas_diarias('2026-12-21 07:00', '2026-12-21 08:00') == [
            ('2026-12-21 07:00', '2026-12-21 08:00'),
        ]

    def test_lacuna_de_varios_dias_vira_janelas_de_24h_ate_o_fim(self):
        assert rg.dividir_em_janelas_diarias('2026-12-17 05:00', '2026-12-20 08:00') == [
            ('2026-12-17 05:00', '2026-12-17 08:00'),
            ('2026-12-17 08:00', '2026-12-18 08:00'),
            ('2026-12-18 08:00', '2026-12-19 08:00'),
            ('2026-12-19 08:00', '2026-12-20 08:00'),
        ]

    def test_sobra_menor_que_2h_vai_pra_primeira_janela(self):
        assert rg.dividir_em_janelas_diarias('2026-12-18 07:30', '2026-12-20 08:00') == [
            ('2026-12-18 07:30', '2026-12-19 08:00'),
            ('2026-12-19 08:00', '2026-12-20 08:00'),
        ]

    def test_janelas_sao_contiguas_e_cobrem_o_periodo(self):
        janelas = rg.dividir_em_janelas_diarias('2026-12-10 08:04', '2026-12-21 11:46')
        assert janelas[0][0] == '2026-12-10 08:04'
        assert janelas[-1][1] == '2026-12-21 11:46'
        assert all(a[1] == b[0] for a, b in zip(janelas, janelas[1:]))


class TestPeriodoUltimaSemana:
    def test_intervalo_tem_exatamente_7_dias(self):
        inicio_str, fim_str = rg.periodo_ultima_semana()
        fmt = '%Y-%m-%d %H:%M'
        inicio = datetime.strptime(inicio_str, fmt)
        fim = datetime.strptime(fim_str, fmt)
        assert fim - inicio == timedelta(days=7)

    def test_fim_e_proximo_do_agora(self):
        _, fim_str = rg.periodo_ultima_semana()
        fim = datetime.strptime(fim_str, '%Y-%m-%d %H:%M')
        agora_utc_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        assert abs((agora_utc_naive - fim).total_seconds()) < 6 * 3600


class FakeResponse:
    def __init__(self, payload=None, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        if self._payload is None:
            raise ValueError('sem JSON')
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f'HTTP {self.status_code}')


class FakeSession:
    """Substitui requests.Session nos testes, sem tocar a rede."""

    def __init__(self, login_resp=None, history_resp=None):
        self.headers = {}
        self._login_resp = login_resp or FakeResponse({'status': 1, 'user_api_hash': 'hash123'})
        self._history_resp = history_resp or FakeResponse(_historico())
        self.calls = []

    def post(self, url, headers=None, data=None):
        self.calls.append(('POST', url, data))
        return self._login_resp

    def get(self, url, headers=None, params=None):
        self.calls.append(('GET', url, params))
        return self._history_resp


class TestLogin:
    def test_envia_credenciais_e_devolve_user_api_hash(self, monkeypatch):
        monkeypatch.setenv('SITE_EMAIL', 'user@example.com')
        monkeypatch.setenv('SITE_PASSWORD', 'segredo')
        session = FakeSession()

        token = rg.login(session)

        assert token == 'hash123'
        metodo, url, data = session.calls[0]
        assert url.endswith('/api/login')
        assert data == {'email': 'user@example.com', 'password': 'segredo'}

    def test_senha_errada_levanta_erro(self, monkeypatch):
        monkeypatch.setenv('SITE_EMAIL', 'user@example.com')
        monkeypatch.setenv('SITE_PASSWORD', 'errada')
        session = FakeSession(login_resp=FakeResponse(
            {'status': 0, 'message': 'E-mail ou senha incorretos.'}, 401))

        try:
            rg.login(session)
            assert False, 'deveria ter levantado RuntimeError'
        except RuntimeError as exc:
            assert 'incorretos' in str(exc)

    def test_resposta_sem_json_levanta_erro(self, monkeypatch):
        monkeypatch.setenv('SITE_EMAIL', 'user@example.com')
        monkeypatch.setenv('SITE_PASSWORD', 'segredo')
        session = FakeSession(login_resp=FakeResponse(None, 500))

        try:
            rg.login(session)
            assert False, 'deveria ter levantado RuntimeError'
        except RuntimeError:
            pass


class TestBuscarHistorico:
    def test_envia_device_id_e_periodo_separados_em_data_e_hora(self):
        session = FakeSession()

        resultado = rg.buscar_historico(session, 'hash123', 7837,
                                        '2026-12-13 08:00', '2026-12-14 08:00')

        assert resultado['distance_sum'] == '327.85 km'
        metodo, url, params = session.calls[0]
        assert url.endswith('/api/get_history')
        assert params['user_api_hash'] == 'hash123'
        assert params['device_id'] == 7837
        assert (params['from_date'], params['from_time']) == ('2026-12-13', '08:00')
        assert (params['to_date'], params['to_time']) == ('2026-12-14', '08:00')

    def test_token_recusado_levanta_erro(self):
        session = FakeSession(history_resp=FakeResponse({'status': 0, 'message': 'unauthorized'}, 401))
        try:
            rg.buscar_historico(session, 'x', 7837, '2026-12-13 08:00', '2026-12-14 08:00')
            assert False, 'deveria ter levantado RuntimeError'
        except RuntimeError:
            pass

    def test_buscar_resumo_combina_busca_e_parse(self):
        session = FakeSession()
        dados = rg.buscar_resumo(session, 'hash123', CARRO_CFG,
                                 '2026-12-13 08:00', '2026-12-14 08:00')
        assert dados['placa'] == 'FJU-4E83'
        assert dados['km_rodados'] == 327.85
