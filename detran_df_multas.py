"""
Consulta as multas de cada carro ativo (com chassi cadastrado) no Detran-DF
via HTTP direto (ver detran_df.py) e grava em Fine (fines.upsert_fine).

Não precisa de login, captcha nem sessão — usa uma credencial de serviço
(client_credentials) pública do próprio site do Detran-DF.

Uso:
  python detran_df_multas.py            # simulação, só mostra o que encontrou
  python detran_df_multas.py --apply    # grava de fato (upsert_fine + commit)
  acrescente --producao para usar o banco do sistema no ar (DATABASE_URL_PRODUCAO)

No Windows, consultar_multas.bat faz --apply --producao. Precisa rodar de um
computador no Brasil (ver detran_df.py). Termina com código 1 se algum carro falhar.

Variáveis de ambiente (.env): DETRAN_DF_CLIENT_ID, DETRAN_DF_CLIENT_SECRET e,
com --producao, DATABASE_URL_PRODUCAO.
"""
import os
import sys

from dotenv import load_dotenv

from extensions import db
from models import Car
from fines import baixar_ausentes, upsert_fine
import detran_df


def processar(app, apply=False):
    with app.app_context():
        try:
            token = detran_df.obter_token_servico()
        except detran_df.DetranDFError as exc:
            print(str(exc))
            sys.exit(1)

        falhas = []
        carros = Car.query.filter_by(active=True).order_by(Car.plate).all()

        for carro in carros:
            if not carro.chassi:
                print(f"{carro.plate}: sem chassi cadastrado — pulei.")
                continue

            try:
                multas = detran_df.consultar_multas_carro(carro, token=token)
            except Exception as exc:
                # Um carro falhar (rede, chassi errado, etc.) não deve impedir os demais.
                print(f"{carro.plate}: falha ao consultar — {exc}")
                falhas.append(carro.plate)
                continue

            if not multas:
                print(f"{carro.plate}: nenhuma multa encontrada.")

            for dados in multas:
                valor_str = f"R$ {dados['valor']:.2f}" if dados.get("valor") is not None else "valor ?"
                print(f"{carro.plate}: AIT {dados['numero_ait']} — "
                      f"{dados.get('descricao') or '?'} — {valor_str}")
                if apply:
                    upsert_fine(carro, dados)

            if apply:
                baixadas = baixar_ausentes(carro, multas)
                db.session.commit()
                print(f"{carro.plate}: {len(multas)} multa(s) gravada(s).")
                for fine in baixadas:
                    print(f"{carro.plate}: AIT {fine.numero_ait} não consta mais no Detran — dei baixa.")
            elif multas:
                print(f"{carro.plate}: {len(multas)} multa(s) encontrada(s) (simulação, sem --apply).")

        if falhas:
            print(f"Consulta incompleta. Falhou em: {', '.join(falhas)}.")
            sys.exit(1)


def usar_banco_de_producao():
    """Aponta DATABASE_URL para o banco de produção. Chamar antes de importar app."""
    load_dotenv()
    url = os.environ.get("DATABASE_URL_PRODUCAO")
    if not url:
        print("DATABASE_URL_PRODUCAO não está configurada no .env.")
        sys.exit(1)
    os.environ["DATABASE_URL"] = url


if __name__ == "__main__":
    aplicar = "--apply" in sys.argv
    if "--producao" in sys.argv:
        usar_banco_de_producao()
    from app import app as flask_app
    processar(flask_app, apply=aplicar)
