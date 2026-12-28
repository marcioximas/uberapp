"""Identifica qual motorista fez um pagamento a partir da linha do extrato."""

import re
import unicodedata

# "PIX RECEBIDO MAURICI21/12": o banco corta o nome e cola a data no fim.
_PIX_RECEBIDO = re.compile(r"\bpix recebido\b\s*(.*)$")
_DATA_NO_FIM = re.compile(r"\s*\d{2}/\d{2}$")
_CPF = re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)")
_MINIMO_LETRAS = 3


def _normalizar(texto):
    texto = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    return " ".join(texto.lower().split())


def _so_digitos(texto):
    return re.sub(r"\D", "", texto or "")


def _nome_no_pix(transacao):
    """Nome (possivelmente cortado) que vem depois de "PIX RECEBIDO", ou ""."""
    encontrado = _PIX_RECEBIDO.search(_normalizar(transacao.description))
    if not encontrado:
        return ""
    return _DATA_NO_FIM.sub("", encontrado.group(1)).strip(" .-")


def _nomes_do_motorista(driver):
    """Nome do motorista e dos pagadores alternativos (separados por vírgula)."""
    nomes = [driver.name] + (driver.payer_names or "").split(",")
    nomes = [_normalizar(n) for n in nomes]
    return [n for n in nomes if len(n) >= _MINIMO_LETRAS]


def _contem(texto, nome):
    return re.search(rf"(?<!\w){re.escape(nome)}(?!\w)", texto) is not None


def tem_nome_de_pagador(transacao):
    """True se o extrato diz quem pagou, mesmo que não seja um motorista conhecido."""
    return bool(_nome_no_pix(transacao))


def identificar_motoristas(transacao, drivers):
    """Retorna os motoristas compatíveis com o pagador, do critério mais forte ao mais fraco.

    CPF, depois nome completo (ou pagador alternativo), depois o nome cortado do PIX.
    Mais de um motorista na lista significa que o critério não bastou para decidir.
    """
    bruto = f"{transacao.description or ''} {transacao.raw_row or ''}"

    cpfs = {_so_digitos(c) for c in _CPF.findall(bruto)}
    por_cpf = [d for d in drivers if d.document and _so_digitos(d.document) in cpfs]
    if por_cpf:
        return por_cpf

    texto = _normalizar(bruto)
    por_nome = [d for d in drivers if any(_contem(texto, n) for n in _nomes_do_motorista(d))]
    if por_nome:
        return por_nome

    nome_pix = _nome_no_pix(transacao)
    if len(nome_pix) < _MINIMO_LETRAS:
        return []
    return [d for d in drivers if any(n.startswith(nome_pix) for n in _nomes_do_motorista(d))]
