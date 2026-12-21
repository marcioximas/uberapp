"""
Gera diariamente (via GitHub Actions) o resumo de KM rodado de cada carro
direto na API do site de rastreamento (Rastreamento BSB / MyBSB — plataforma
monitoramento.mybsb.com.br), buscando desde o fim da última janela gravada
(ou as últimas 24 horas na primeira execução), e grava uma GPSReading já
confirmada (vem da API do rastreador, não de IA lendo um print — não precisa
de revisão humana como o fluxo de upload manual).

O login pela página web tem captcha (Cloudflare Turnstile); por isso usa-se a
API do app de celular (/api/login + /api/get_history), que não tem.

Variáveis de ambiente esperadas:
  SITE_EMAIL     - e-mail de login do site de rastreamento
  SITE_PASSWORD  - senha de login do site de rastreamento
"""
import os
import re
import sys
from datetime import date, datetime, timedelta

import requests

from extensions import db
from models import Car, GPSReading

BASE_URL = 'https://monitoramento.mybsb.com.br'
API_URL = f'{BASE_URL}/api'
TZ_SP = 'America/Sao_Paulo'

# Carros monitorados: placa e apelido (como aparecem no site) -> id do
# rastreador na plataforma. Descoberto em /api/get_devices. Se a frota mudar,
# atualize aqui (ou troque por uma consulta dinâmica a esse endpoint).
CARROS_MONITORADOS = [
    {'placa': 'FJU-4E83', 'apelido': 'HB20S', 'device_id': 7837},
    {'placa': 'FTE-7D54', 'apelido': 'VOYAGE', 'device_id': 7838},
    {'placa': 'GHV-7A82', 'apelido': 'GOL', 'device_id': 7839},
    {'placa': 'SGU-6H82', 'apelido': '208', 'device_id': 7841},
    {'placa': 'TUZ-7J71', 'apelido': '208', 'device_id': 7842},
]


def _agora_brasilia():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(TZ_SP))
    except Exception:
        # Fallback sem tzdata instalado: Brasília é UTC-3 o ano todo (sem horário de verão).
        from datetime import timezone
        return datetime.now(timezone.utc) - timedelta(hours=3)


def periodo_ultimas_24h():
    agora = _agora_brasilia()
    inicio = agora - timedelta(hours=24)
    fmt = '%Y-%m-%d %H:%M'
    return inicio.strftime(fmt), agora.strftime(fmt)


def dividir_em_janelas_diarias(datetime_from, datetime_to):
    """Quebra o período ('YYYY-MM-DD HH:MM') em janelas de 24h que terminam no
    horário de datetime_to, da mais antiga pra mais recente.

    A API do rastreador conta KM a menos em janelas longas (numa lacuna de 11
    dias o SGU-6H82 veio com ~900 km a menos que a soma dia a dia), então,
    quando a rotina diária fica dias sem rodar, cada dia é buscado separado.
    Uma sobra menor que 2h no início é anexada à primeira janela, pra não
    gerar uma leitura minúscula."""
    fmt = '%Y-%m-%d %H:%M'
    inicio = datetime.strptime(datetime_from, fmt)
    fim = datetime.strptime(datetime_to, fmt)
    bordas = [fim]
    while bordas[0] - timedelta(hours=24) > inicio:
        bordas.insert(0, bordas[0] - timedelta(hours=24))
    if len(bordas) > 1 and bordas[0] - inicio < timedelta(hours=2):
        bordas.pop(0)
    bordas.insert(0, inicio)
    return [(a.strftime(fmt), b.strftime(fmt)) for a, b in zip(bordas, bordas[1:])]


def periodo_ultima_semana():
    agora = _agora_brasilia()
    inicio = agora - timedelta(days=7)
    fmt = '%Y-%m-%d %H:%M'
    return inicio.strftime(fmt), agora.strftime(fmt)


def login(session):
    """Faz login na API e devolve o user_api_hash usado nas demais chamadas."""
    resp = session.post(
        f'{API_URL}/login',
        headers={'Accept': 'application/json'},
        data={'email': os.environ['SITE_EMAIL'], 'password': os.environ['SITE_PASSWORD']},
    )
    try:
        dados = resp.json()
    except ValueError:
        raise RuntimeError(f'Falha no login: HTTP {resp.status_code} (resposta não é JSON)')
    if resp.status_code != 200 or dados.get('status') != 1 or not dados.get('user_api_hash'):
        raise RuntimeError(f"Falha no login: HTTP {resp.status_code} - {dados.get('message')}")
    return dados['user_api_hash']


def buscar_historico(session, token, device_id, datetime_from, datetime_to):
    """Chama /api/get_history do rastreador para o período ('YYYY-MM-DD HH:MM')
    e devolve o JSON (distance_sum, move_duration, top_speed, hodometro, ...)."""
    data_de, hora_de = datetime_from.split(' ')
    data_ate, hora_ate = datetime_to.split(' ')
    resp = session.get(
        f'{API_URL}/get_history',
        headers={'Accept': 'application/json'},
        params={
            'user_api_hash': token,
            'lang': 'pt',
            'device_id': device_id,
            'from_date': data_de,
            'from_time': hora_de,
            'to_date': data_ate,
            'to_time': hora_ate,
        },
    )
    if resp.status_code == 401:
        raise RuntimeError('API do rastreador recusou o token (HTTP 401).')
    if resp.status_code == 404:
        raise RuntimeError(f'Rastreador {device_id} não encontrado na API (HTTP 404).')
    resp.raise_for_status()
    return resp.json()


def parsear_historico(historico, carro_cfg, datetime_from, datetime_to):
    """Converte o JSON do get_history no mesmo formato de dados usado para
    gravar a leitura. Placa/apelido vêm da configuração (a API não os devolve
    no histórico); o período é a janela pedida."""
    if not isinstance(historico, dict) or 'distance_sum' not in historico:
        return None
    return {
        'motorista': None,
        'placa': carro_cfg.get('placa'),
        'apelido': carro_cfg.get('apelido'),
        'periodo_inicio': datetime_from,
        'periodo_fim': datetime_to,
        'km_rodados': _parse_num(historico.get('distance_sum')),
        'tempo_em_movimento_minutos': _parse_duracao_minutos(historico.get('move_duration')),
        'velocidade_maxima': _parse_num(historico.get('top_speed')),
    }


def buscar_resumo(session, token, carro_cfg, datetime_from, datetime_to):
    """Busca e converte o resumo do período de um carro (ou None se não der)."""
    historico = buscar_historico(session, token, carro_cfg['device_id'],
                                 datetime_from, datetime_to)
    return parsear_historico(historico, carro_cfg, datetime_from, datetime_to)


def _parse_num(texto):
    # O relatório usa ponto como separador decimal (ex: "248.64 Km"), sem
    # separador de milhar — só troca vírgula por ponto por segurança.
    m = re.search(r'([\d.,]+)', texto or '')
    return float(m.group(1).replace(',', '.')) if m else None


def _parse_duracao_minutos(texto):
    """Converte '34h 6min 18s' em minutos totais (arredondando os segundos)."""
    if not texto:
        return None
    h = re.search(r'(\d+)\s*h', texto)
    m = re.search(r'(\d+)\s*min', texto)
    s = re.search(r'(\d+)\s*s', texto)
    if not (h or m or s):
        return None
    total = 0
    if h:
        total += int(h.group(1)) * 60
    if m:
        total += int(m.group(1))
    if s:
        total += round(int(s.group(1)) / 60)
    return total


def _normalizar_placa(placa):
    return (placa or '').upper().replace(' ', '').replace('-', '')


def resolver_carro(placa, apelido):
    """Acha o Car pela placa; se não achar, tenta casar o apelido do carro
    (Car.model) dentro do texto do dispositivo e, nesse caso, já corrige a placa."""
    placa_norm = _normalizar_placa(placa)
    if placa_norm:
        for carro in Car.query.filter_by(active=True).all():
            if _normalizar_placa(carro.plate) == placa_norm:
                return carro

    apelido_norm = (apelido or '').replace(' ', '').upper()
    if apelido_norm:
        for carro in Car.query.filter_by(active=True).all():
            modelo_norm = (carro.model or '').replace(' ', '').upper()
            if modelo_norm and (modelo_norm in apelido_norm or apelido_norm in modelo_norm):
                if placa:
                    carro.plate = placa
                    db.session.commit()
                return carro
    return None


def _periodo_fim_da_ultima_automatica(carro):
    """Devolve o periodo_fim (datetime) embutido na tag da última leitura
    automática confirmada do carro, ou None se não houver nenhuma."""
    ultima = GPSReading.query.filter(
        GPSReading.car_id == carro.id,
        GPSReading.confirmed_km.isnot(None),
        GPSReading.image_filename.like('relatorio-gps-automatico:%'),
        GPSReading.image_filename.notlike('relatorio-gps-automatico:baseline:%'),
    ).order_by(GPSReading.reading_date.desc(), GPSReading.created_at.desc()).first()
    if not ultima:
        return None

    partes = ultima.image_filename.split(':', 2)
    if len(partes) < 3:
        return None
    try:
        return datetime.strptime(partes[2], '%Y-%m-%d %H:%M')
    except ValueError:
        return None


def salvar_leitura_automatica(dados, carro):
    """Grava uma GPSReading já 'confirmed' (sem revisão humana) a partir do
    relatório da API do rastreador, e atualiza o current_km do carro (o
    relatório dá KM rodado no período, então soma ao km atual — e só avança
    o odômetro do carro se o resultado for maior que o atual, mesma regra
    usada na revisão manual).

    Se o período deste relatório começar antes do período coberto pela
    última leitura automática (ex.: o workflow foi disparado de novo menos
    de 24h depois, manualmente), a janela se sobrepõe à anterior e o mesmo
    trecho de KM seria contado duas vezes — nesse caso não grava nada e
    devolve None."""
    periodo_inicio_str = dados.get('periodo_inicio')
    if periodo_inicio_str:
        periodo_fim_ultima = _periodo_fim_da_ultima_automatica(carro)
        if periodo_fim_ultima:
            try:
                periodo_inicio_novo = datetime.strptime(periodo_inicio_str, '%Y-%m-%d %H:%M')
            except ValueError:
                periodo_inicio_novo = None
            if periodo_inicio_novo and periodo_inicio_novo < periodo_fim_ultima:
                return None

    km_delta = dados.get('km_rodados') or 0
    km_base = carro.current_km or 0
    km_confirmado = km_base + km_delta

    vel = dados.get('velocidade_maxima')
    vel_int = round(vel) if vel is not None else None

    # O relatório automático cobre as últimas ~24h: rodando às 08:00, ele vai
    # de ontem 08:00 até hoje 08:00 — ou seja, é quase inteiramente o KM que o
    # carro rodou ONTEM. Datar a leitura pelo fim do período (hoje) jogava esse
    # KM no dia seguinte na visão "por dia" do gráfico; usa-se o início do
    # período pra o KM cair no dia em que o carro realmente rodou.
    reading_date = date.today() - timedelta(days=1)
    if dados.get('periodo_inicio'):
        try:
            reading_date = datetime.strptime(dados['periodo_inicio'][:10], '%Y-%m-%d').date()
        except ValueError:
            pass
    elif dados.get('periodo_fim'):
        try:
            reading_date = (
                datetime.strptime(dados['periodo_fim'][:10], '%Y-%m-%d').date()
                - timedelta(days=1)
            )
        except ValueError:
            pass

    tem_leitura_confirmada = GPSReading.query.filter(
        GPSReading.car_id == carro.id, GPSReading.confirmed_km.isnot(None)
    ).first() is not None

    if not tem_leitura_confirmada:
        # Primeira leitura confirmada do carro: sem uma leitura anterior pra
        # comparar, o gráfico de KM por mês (que soma avanços entre leituras
        # consecutivas) não teria como calcular nenhum delta hoje. Grava uma
        # leitura baseline com o KM que o carro já tinha antes do período
        # coberto por este relatório, pra já existir o par.
        baseline_date = reading_date - timedelta(days=1)
        db.session.add(GPSReading(
            car_id=carro.id,
            image_filename=f"relatorio-gps-automatico:baseline:{dados.get('placa')}",
            extracted_km=km_base,
            confidence_note="Leitura baseline gerada automaticamente (primeira leitura confirmada do carro).",
            status='confirmed',
            confirmed_km=km_base,
            reading_date=baseline_date,
        ))

    leitura = GPSReading(
        car_id=carro.id,
        image_filename=f"relatorio-gps-automatico:{dados.get('placa')}:{dados.get('periodo_fim')}",
        extracted_km=km_confirmado,
        extracted_max_speed=vel_int,
        extracted_moving_time_minutes=dados.get('tempo_em_movimento_minutos'),
        raw_ai_response=None,
        confidence_note=f"Gerado automaticamente via API do rastreador (placa {dados.get('placa')}).",
        status='confirmed',
        confirmed_km=km_confirmado,
        confirmed_max_speed=vel_int,
        confirmed_moving_time_minutes=dados.get('tempo_em_movimento_minutos'),
        reading_date=reading_date,
    )
    db.session.add(leitura)

    if km_confirmado > km_base:
        carro.current_km = km_confirmado

    db.session.commit()
    return leitura


def processar(app):
    datetime_from_padrao, datetime_to = periodo_ultimas_24h()

    session = requests.Session()
    session.headers['User-Agent'] = 'uberapp-relatorio-gps/1.0'
    token = login(session)

    gravados = 0
    falhas = []
    with app.app_context():
        for carro_cfg in CARROS_MONITORADOS:
            try:
                carro_configurado = resolver_carro(carro_cfg['placa'], None)
                periodo_fim_ultima = (
                    _periodo_fim_da_ultima_automatica(carro_configurado)
                    if carro_configurado else None
                )
                datetime_from = (
                    periodo_fim_ultima.strftime('%Y-%m-%d %H:%M')
                    if periodo_fim_ultima else datetime_from_padrao
                )
                if datetime_from >= datetime_to:
                    # Já existe leitura cobrindo até agora (ex.: job disparado de novo
                    # manualmente logo em seguida): não há período novo pra buscar.
                    print(f"PULADO (sem período novo desde a última leitura): "
                          f"placa={carro_cfg['placa']} desde={datetime_from}")
                    continue
                # Janelas gravadas em ordem: se uma falhar no meio, as anteriores
                # ficam salvas e a próxima execução retoma do fim da última.
                for janela_de, janela_ate in dividir_em_janelas_diarias(datetime_from, datetime_to):
                    dados = buscar_resumo(session, token, carro_cfg, janela_de, janela_ate)
                    if not dados or not dados.get('placa'):
                        print(f"Não consegui extrair dados para a placa {carro_cfg['placa']}")
                        falhas.append(carro_cfg['placa'])
                        break

                    carro = resolver_carro(dados.get('placa'), dados.get('apelido'))
                    if carro is None:
                        print(f"Carro não encontrado no banco para a placa {dados['placa']}")
                        falhas.append(dados['placa'])
                        break

                    leitura = salvar_leitura_automatica(dados, carro)
                    if leitura is None:
                        print(f"PULADO (período sobreposto à última leitura automática): "
                              f"placa={dados['placa']} periodo={dados.get('periodo_inicio')} "
                              f"-> {dados.get('periodo_fim')}")
                        continue
                    gravados += 1
                    print(f"OK: placa={dados['placa']} km_rodados={dados.get('km_rodados', 0):.2f} "
                          f"km_atual={carro.current_km:.2f} periodo={dados.get('periodo_inicio')} "
                          f"-> {dados.get('periodo_fim')}")
            except Exception as exc:
                # Um carro falhar (rede, sessão, etc.) não deve impedir os demais,
                # mas precisa deixar o job vermelho (ver sys.exit abaixo) — senão a
                # falha só aparece dias depois, na conferência semanal.
                print(f"Falha ao processar placa {carro_cfg['placa']}: {exc}")
                falhas.append(carro_cfg['placa'])

    print(f'{gravados} leitura(s) gravada(s).')

    if falhas:
        print(f"\n{len(falhas)} carro(s) com falha na leitura de hoje: {', '.join(falhas)}")

    return falhas


if __name__ == '__main__':
    from app import app as flask_app
    if processar(flask_app):
        sys.exit(1)
