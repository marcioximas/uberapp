"""Importação do extrato CSV do Itaú e conciliação com os aluguéis fixos esperados."""

import csv
import io
import re
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from openpyxl import load_workbook

from extensions import db
from identificacao import identificar_motoristas, tem_nome_de_pagador
from models import (
    Driver,
    ImportBatch,
    Transaction,
    RentalAgreement,
    ExpectedCharge,
    TOLERANCIA_DIAS,
)
from recebimentos import alocar, aplicar_creditos, pagar_contrato
from recorrencia import gerar_datas_vencimento

# Aliases de nomes de coluna (case/acento-insensível) usados para localizar o cabeçalho real
COLUNA_ALIASES = {
    "data": ["data", "dt.", "data lancamento", "data lanc"],
    "descricao": ["lancamento", "historico", "descricao", "detalhes"],
    "valor": ["valor", "valor (r$)", "vlr", "valor(r$)"],
}


# Linhas do extrato Itaú que não são pagamentos: saldos do dia e aplicação automática
PREFIXOS_IGNORADOS = ("saldo ", "sdo ", "apl aplic", "res aplic", "rendimentos rend pago aplic")


class ImportadorError(Exception):
    pass


def _normalizar(texto):
    import unicodedata

    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    return texto.strip().lower()


def _linha_interna(descricao):
    """True para saldos e movimentos da aplicação automática, que não são pagamentos."""
    return " ".join(_normalizar(descricao).split()).startswith(PREFIXOS_IGNORADOS)


def _detectar_delimitador(linhas):
    amostra = "\n".join(linhas[:5])
    try:
        dialect = csv.Sniffer().sniff(amostra, delimiters=";,")
        return dialect.delimiter
    except csv.Error:
        return ";" if amostra.count(";") >= amostra.count(",") else ","


def _encontrar_indices_cabecalho(linhas, delimitador):
    for i, linha in enumerate(linhas[:15]):
        celulas = [_normalizar(c) for c in linha.split(delimitador)]
        indices = {}
        for campo, aliases in COLUNA_ALIASES.items():
            for idx, celula in enumerate(celulas):
                if celula in aliases:
                    indices[campo] = idx
                    break
        if len(indices) == len(COLUNA_ALIASES):
            return i, indices
    return None, None


def _parse_valor(valor_str):
    valor_str = valor_str.strip().replace("R$", "").strip()
    if not valor_str:
        raise InvalidOperation("valor vazio")
    negativo = valor_str.startswith("-") or (valor_str.startswith("(") and valor_str.endswith(")"))
    valor_str = valor_str.strip("()").lstrip("-").strip()
    if "," in valor_str and "." in valor_str:
        # formato BR: 1.234,56
        valor_str = valor_str.replace(".", "").replace(",", ".")
    elif "," in valor_str:
        valor_str = valor_str.replace(",", ".")
    valor = Decimal(valor_str)
    return -valor if negativo else valor


def _parse_data(data_str):
    if isinstance(data_str, datetime):
        return data_str.date()
    if isinstance(data_str, date):
        return data_str
    data_str = data_str.strip()
    for formato in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(data_str, formato).date()
        except ValueError:
            continue
    raise ValueError(f"data inválida: {data_str}")


def parse_itau_csv(file_stream):
    """Lê o CSV do extrato Itaú e retorna (linhas_validas, linhas_ignoradas).

    linhas_validas: list[dict] com keys date, description, amount, raw_row
    linhas_ignoradas: contagem de linhas que não puderam ser interpretadas
    """
    raw_bytes = file_stream.read()
    try:
        texto = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = raw_bytes.decode("latin-1")

    linhas = [l for l in texto.splitlines() if l.strip()]
    if not linhas:
        raise ImportadorError("Arquivo CSV vazio.")

    delimitador = _detectar_delimitador(linhas)
    idx_cabecalho, indices = _encontrar_indices_cabecalho(linhas, delimitador)
    if idx_cabecalho is None:
        raise ImportadorError(
            "Não foi possível localizar as colunas de data/descrição/valor no CSV."
        )

    linhas_validas = []
    linhas_ignoradas = 0
    for linha in linhas[idx_cabecalho + 1 :]:
        celulas = linha.split(delimitador)
        max_idx = max(indices.values())
        if len(celulas) <= max_idx:
            linhas_ignoradas += 1
            continue
        try:
            data_transacao = _parse_data(celulas[indices["data"]])
            valor = _parse_valor(celulas[indices["valor"]])
        except (ValueError, InvalidOperation):
            linhas_ignoradas += 1
            continue
        descricao = celulas[indices["descricao"]].strip()
        if _linha_interna(descricao):
            linhas_ignoradas += 1
            continue
        linhas_validas.append(
            {
                "date": data_transacao,
                "description": descricao,
                "amount": valor,
                "raw_row": linha,
            }
        )

    if not linhas_validas:
        raise ImportadorError("Nenhuma linha válida encontrada no CSV.")

    return linhas_validas, linhas_ignoradas


def _cabecalho_planilha(linhas):
    """Procura o cabeçalho nas primeiras linhas. Retorna (posição, índices) ou (None, None)."""
    for linha_idx, linha in enumerate(linhas[:15]):
        celulas = [_normalizar(str(c or "")) for c in linha]
        indices = {}
        for campo, aliases in COLUNA_ALIASES.items():
            for idx, celula in enumerate(celulas):
                if celula in aliases:
                    indices[campo] = idx
                    break
        if len(indices) == len(COLUNA_ALIASES):
            return linha_idx, indices
    return None, None


def parse_planilha_xlsx(file_stream):
    """Lê a primeira aba que tenha colunas de data, descrição e valor.

    O extrato .xlsx do Itaú tem várias abas e abre em "Posição Consolidada"; os
    lançamentos ficam em outra. Não usa read_only porque esse arquivo declara um tamanho
    errado para as abas, e nesse modo o openpyxl deixaria linhas de fora.
    """
    try:
        workbook = load_workbook(file_stream, data_only=True)
    except Exception as exc:
        raise ImportadorError("Não foi possível abrir a planilha Excel (.xlsx).") from exc

    cabecalho = None
    for worksheet in workbook.worksheets:
        linhas = list(worksheet.iter_rows(values_only=True))
        cabecalho, indices = _cabecalho_planilha(linhas)
        if cabecalho is not None:
            break

    if cabecalho is None:
        raise ImportadorError(
            "Não foi possível localizar as colunas de data/descrição/valor na planilha."
        )

    linhas_validas = []
    linhas_ignoradas = 0
    max_idx = max(indices.values())
    for linha in linhas[cabecalho + 1 :]:
        if len(linha) <= max_idx or not any(c is not None for c in linha):
            continue
        try:
            data_transacao = _parse_data(linha[indices["data"]])
            valor = _parse_valor(str(linha[indices["valor"]] or ""))
        except (ValueError, InvalidOperation, AttributeError):
            linhas_ignoradas += 1
            continue
        descricao = str(linha[indices["descricao"]] or "").strip()
        if _linha_interna(descricao):
            linhas_ignoradas += 1
            continue
        linhas_validas.append(
            {
                "date": data_transacao,
                "description": descricao,
                "amount": valor,
                "raw_row": " | ".join(str(c or "") for c in linha),
            }
        )

    workbook.close()
    if not linhas_validas:
        raise ImportadorError("Nenhuma linha válida encontrada na planilha.")

    return linhas_validas, linhas_ignoradas


def _chave(data, descricao, valor):
    return data, _normalizar(descricao or ""), Decimal(valor).quantize(Decimal("0.01"))


def _so_linhas_novas(linhas):
    """Descarta linhas já importadas (mesma data, descrição e valor).

    Compara quantidades: dois lançamentos iguais no mesmo dia continuam sendo dois.
    """
    datas = [linha["date"] for linha in linhas]
    existentes = Counter(
        _chave(t.transaction_date, t.description, t.amount)
        for t in Transaction.query.filter(
            Transaction.transaction_date >= min(datas), Transaction.transaction_date <= max(datas)
        )
    )
    novas = []
    for linha in linhas:
        chave = _chave(linha["date"], linha["description"], linha["amount"])
        if existentes[chave] > 0:
            existentes[chave] -= 1
        else:
            novas.append(linha)
    return novas


def _importar_linhas(linhas, ignoradas, filename, user_id):
    total = len(linhas)
    linhas = _so_linhas_novas(linhas)
    if not linhas:
        raise ImportadorError("Todas as linhas deste arquivo já foram importadas antes.")

    batch = ImportBatch(
        filename=filename,
        imported_by_user_id=user_id,
        row_count=len(linhas),
        skipped_row_count=ignoradas,
    )
    batch.repetidas = total - len(linhas)  # só para o aviso na tela, não vai para o banco
    db.session.add(batch)
    db.session.flush()

    for linha in linhas:
        transacao = Transaction(
            import_batch_id=batch.id,
            transaction_date=linha["date"],
            description=linha["description"],
            amount=linha["amount"],
            raw_row=linha["raw_row"],
        )
        db.session.add(transacao)

    db.session.commit()

    # Uma semana à frente, para reconhecer quem paga antes do vencimento
    gerar_cobrancas_esperadas(until_date=date.today() + timedelta(days=7))
    conciliar_transacoes(batch_id=batch.id)
    atualizar_status_cobrancas()
    db.session.commit()

    return batch


def importar_extrato(file_stream, filename, user_id):
    """Importa o CSV do extrato e roda a conciliação automática."""
    linhas, ignoradas = parse_itau_csv(file_stream)
    return _importar_linhas(linhas, ignoradas, filename, user_id)


def importar_planilha_financeira(file_stream, filename, user_id):
    """Importa CSV ou XLSX de controle mensal como transações conciliáveis."""
    if filename.lower().endswith(".xlsx"):
        linhas, ignoradas = parse_planilha_xlsx(file_stream)
    else:
        linhas, ignoradas = parse_itau_csv(file_stream)
    return _importar_linhas(linhas, ignoradas, filename, user_id)


def cancelar_cobrancas_fora_da_vigencia():
    """Remove cobranças sem pagamento antes do início ou depois da validade/fim do contrato.

    Cobranças com algum pagamento (do extrato ou confirmado manualmente) são mantidas.
    Retorna quantas foram removidas. Não faz commit.
    """
    cobrancas = (
        ExpectedCharge.query.join(RentalAgreement)
        .filter(
            db.or_(
                ExpectedCharge.due_date < RentalAgreement.start_date,
                ExpectedCharge.due_date > RentalAgreement.valid_until,
                db.and_(
                    RentalAgreement.active.is_(False),
                    RentalAgreement.end_date.isnot(None),
                    ExpectedCharge.due_date > RentalAgreement.end_date,
                ),
            ),
            ExpectedCharge.manually_confirmed.is_(False),
            ExpectedCharge.status != "matched",
            ~ExpectedCharge.allocations.any(),
        )
        .all()
    )
    for cobranca in cobrancas:
        db.session.delete(cobranca)
    return len(cobrancas)


def gerar_cobrancas_esperadas(until_date=None):
    """Gera ExpectedCharge para todo agreement ativo, do start_date até until_date (padrão: hoje).

    Nunca passa da validade do contrato (valid_until), quando preenchida.
    """
    until_date = until_date or date.today()
    cancelar_cobrancas_fora_da_vigencia()

    for agreement in RentalAgreement.query.filter_by(active=True).all():
        fim = agreement.end_date or until_date
        fim = min(fim, until_date, agreement.valid_until or until_date)
        datas = gerar_datas_vencimento(
            agreement.start_date, agreement.frequency, agreement.weekday, agreement.day_of_month, fim
        )
        for due_date in datas:
            existe = ExpectedCharge.query.filter_by(
                rental_agreement_id=agreement.id, due_date=due_date
            ).first()
            if not existe:
                db.session.add(
                    ExpectedCharge(
                        rental_agreement_id=agreement.id,
                        due_date=due_date,
                        amount_expected=agreement.amount,
                    )
                )
    db.session.commit()
    aplicar_creditos()
    db.session.commit()


def _conciliar_por_valor(transacao):
    """Sem nome no extrato: casa valor exato e vencimento próximo, se só couber um contrato."""
    candidatas = [
        c
        for c in ExpectedCharge.query.filter(ExpectedCharge.status != "matched").all()
        if abs((transacao.transaction_date - c.due_date).days) <= TOLERANCIA_DIAS
        and not c.allocations
        and transacao.amount in (c.amount_expected, c.agreement.discounted_amount)
    ]
    if not candidatas or len({c.rental_agreement_id for c in candidatas}) > 1:
        return

    # Cadências semanais (7 dias) com tolerância de alguns dias fazem janelas vizinhas se
    # sobreporem — nesse caso, casa com o vencimento mais próximo, desde que não haja empate.
    candidatas.sort(key=lambda c: abs((transacao.transaction_date - c.due_date).days))
    distancias = [abs((transacao.transaction_date - c.due_date).days) for c in candidatas]
    if len(distancias) > 1 and distancias[0] == distancias[1]:
        return
    alocar(transacao, candidatas[0], "auto", com_desconto=True)


def conciliar_transacoes(batch_id=None):
    """Usa os recebimentos ainda não conciliados para quitar as cobranças esperadas.

    Com o pagador identificado, quita as cobranças em aberto do contrato dele, da mais
    antiga para a mais nova (aceita pagamento parcial ou de várias semanas). Se o pagador é
    desconhecido, ou se cabe em mais de um contrato, fica para vincular manualmente.
    """
    drivers = Driver.query.all()
    query = Transaction.query.filter_by(status="unmatched").filter(Transaction.amount > 0)
    if batch_id is not None:
        query = query.filter_by(import_batch_id=batch_id)

    for transacao in query.order_by(Transaction.transaction_date, Transaction.id).all():
        if transacao.allocations:
            continue  # sobra de um pagamento já conciliado (ver aplicar_creditos)
        motoristas = identificar_motoristas(transacao, drivers)
        if motoristas:
            contratos = [
                a
                for d in motoristas
                for a in d.rental_agreements
                if a.start_date <= transacao.transaction_date
                and any(c.status != "matched" for c in a.expected_charges)
            ]
            if len(contratos) == 1:
                pagar_contrato(transacao, contratos[0])
        elif not tem_nome_de_pagador(transacao):
            _conciliar_por_valor(transacao)

    db.session.commit()


def atualizar_status_cobrancas():
    """Recomputa o status (pending/late/missing) de todas as cobranças ainda não conciliadas."""
    hoje = date.today()
    for cobranca in ExpectedCharge.query.filter(ExpectedCharge.status != "matched").all():
        cobranca.recompute_status(hoje)
    db.session.commit()
