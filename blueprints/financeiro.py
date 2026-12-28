from datetime import datetime, date, timedelta

from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user

from extensions import db
from forms import (
    CSVUploadForm,
    ManualAssignForm,
    RecurringItemForm,
    AdHocEntryForm,
    CashSettingsForm,
    PartnerContributionForm,
)
from models import (
    ExpectedCharge,
    Transaction,
    ImportBatch,
    Car,
    RentalAgreement,
    RecurringItem,
    RecurringOccurrence,
    AdHocEntry,
    CashSettings,
    PartnerContribution,
    PartnerContributionOccurrence,
    SOCIOS,
)
from importador import (
    importar_planilha_financeira,
    ImportadorError,
    gerar_cobrancas_esperadas,
    atualizar_status_cobrancas,
)
from contas_fixas import gerar_ocorrencias, sincronizar_aporte_automatico
from recorrencia import data_enesima_parcela, datas_das_parcelas
from projecao import calcular_projecao, calcular_saldo_atual
from recebimentos import alocar, desvincular, resumo_devedores
from whatsapp import enviar_cobranca, WhatsAppError

financeiro_bp = Blueprint("financeiro", __name__, url_prefix="/financeiro")


@financeiro_bp.route("/importar", methods=["GET", "POST"])
@login_required
def importar():
    form = CSVUploadForm()
    if form.validate_on_submit():
        try:
            batch = importar_planilha_financeira(
                form.file.data.stream, form.file.data.filename, current_user.id
            )
        except ImportadorError as e:
            flash(str(e), "danger")
            return render_template("financeiro/upload.html", form=form)

        msg = f"Importação concluída: {batch.row_count} linhas importadas."
        if batch.skipped_row_count:
            msg += f" {batch.skipped_row_count} linha(s) ignorada(s) por formato inválido."
        if batch.repetidas:
            msg += f" {batch.repetidas} linha(s) já importada(s) antes foram puladas."
        flash(msg, "success")
        return redirect(url_for("financeiro.conciliacao"))

    return render_template("financeiro/upload.html", form=form)


@financeiro_bp.route("/conciliacao")
@login_required
def conciliacao():
    gerar_cobrancas_esperadas()
    atualizar_status_cobrancas()

    status_filter = request.args.get("status")
    query = ExpectedCharge.query
    if status_filter:
        query = query.filter_by(status=status_filter)
    hoje = date.today()
    limite = hoje + timedelta(days=7)
    mostrar_futuras = request.args.get("futuras") == "1"
    if not mostrar_futuras:
        query = query.filter(ExpectedCharge.due_date <= limite)
    cobrancas = query.order_by(ExpectedCharge.due_date.desc()).limit(200).all()

    transacoes_pendentes = (
        Transaction.query.filter_by(status="unmatched")
        .order_by(Transaction.transaction_date.desc())
        .all()
    )

    candidatas = (
        ExpectedCharge.query.filter(
            ExpectedCharge.status.in_(["pending", "late", "missing"]),
            ExpectedCharge.due_date <= hoje + timedelta(days=30),
        )
        .order_by(ExpectedCharge.due_date)
        .all()
    )
    forms_atribuicao = {}
    for transacao in transacoes_pendentes:
        form = ManualAssignForm(prefix=f"t{transacao.id}")
        form.expected_charge_id.choices = [
            (
                c.id,
                f"{c.agreement.car.plate} - {c.agreement.driver.name} - "
                f"R$ {c.restante:.2f}"
                + (
                    f" (ou R$ {c.agreement.discounted_amount:.2f} com desconto)"
                    if c.agreement.discounted_amount and not c.allocations
                    else ""
                )
                + f" - vence {c.due_date.strftime('%d/%m/%Y')}",
            )
            for c in candidatas
        ]
        forms_atribuicao[transacao.id] = form

    return render_template(
        "financeiro/conciliacao.html",
        cobrancas=cobrancas,
        transacoes_pendentes=transacoes_pendentes,
        forms_atribuicao=forms_atribuicao,
        status_filter=status_filter,
        devedores=resumo_devedores(),
        contratos_vencendo=RentalAgreement.vencendo(hoje),
        hoje=hoje,
        limite=limite,
        mostrar_futuras=mostrar_futuras,
    )


@financeiro_bp.route("/transacoes/<int:transaction_id>/atribuir", methods=["POST"])
@login_required
def atribuir_transacao(transaction_id):
    transacao = Transaction.query.get_or_404(transaction_id)
    if transacao.restante <= 0:
        flash("Só dá para vincular a um aluguel um recebimento com valor disponível.", "danger")
        return redirect(url_for("financeiro.conciliacao"))
    form = ManualAssignForm(prefix=f"t{transacao.id}")
    candidatas = ExpectedCharge.query.filter(
        ExpectedCharge.status.in_(["pending", "late", "missing"])
    ).all()
    form.expected_charge_id.choices = [(c.id, "") for c in candidatas]

    if form.validate_on_submit():
        cobranca = ExpectedCharge.query.get_or_404(form.expected_charge_id.data)
        alocar(transacao, cobranca, "manual", com_desconto=True)
        db.session.commit()
        flash("Transação vinculada com sucesso.", "success")
        if transacao.restante > 0:
            flash(
                f"Sobraram R$ {transacao.restante:.2f} deste pagamento: vincule a outra "
                "cobrança ou ignore.",
                "info",
            )
        if cobranca.restante > 0:
            flash(f"Ainda faltam R$ {cobranca.restante:.2f} nesta cobrança.", "info")
    else:
        flash("Selecione uma cobrança válida.", "danger")

    return redirect(url_for("financeiro.conciliacao"))


@financeiro_bp.route("/transacoes/<int:transaction_id>/desvincular", methods=["POST"])
@login_required
def desvincular_transacao(transaction_id):
    transacao = Transaction.query.get_or_404(transaction_id)
    desvincular(transacao)
    db.session.commit()
    flash("Pagamento desvinculado. Ele voltou para as transações não conciliadas.", "info")
    return redirect(url_for("financeiro.conciliacao"))


@financeiro_bp.route("/transacoes/<int:transaction_id>/ignorar", methods=["POST"])
@login_required
def ignorar_transacao(transaction_id):
    transacao = Transaction.query.get_or_404(transaction_id)
    transacao.status = "ignored"
    db.session.commit()
    flash("Transação marcada como ignorada.", "info")
    return redirect(url_for("financeiro.conciliacao"))


@financeiro_bp.route("/cobrancas/<int:charge_id>/notificar", methods=["POST"])
@login_required
def notificar_cobranca(charge_id):
    cobranca = ExpectedCharge.query.get_or_404(charge_id)
    try:
        enviar_cobranca(cobranca)
    except WhatsAppError as e:
        flash(f"Não foi possível enviar o WhatsApp: {e}", "danger")
    else:
        cobranca.notified_at = datetime.utcnow()
        cobranca.notified_count = (cobranca.notified_count or 0) + 1
        db.session.commit()
        flash(f"Cobrança enviada via WhatsApp para {cobranca.agreement.driver.name}.", "success")
    return redirect(url_for("financeiro.conciliacao"))


@financeiro_bp.route("/cobrancas/<int:charge_id>/confirmar-manual", methods=["POST"])
@login_required
def confirmar_manual(charge_id):
    cobranca = ExpectedCharge.query.get_or_404(charge_id)
    cobranca.manually_confirmed = True
    cobranca.confirmed_by_user_id = current_user.id
    cobranca.confirmed_at = datetime.utcnow()
    cobranca.status = "matched"
    db.session.commit()
    flash("Cobrança confirmada manualmente como recebida.", "success")
    return redirect(request.referrer or url_for("financeiro.conciliacao"))


@financeiro_bp.route("/cobrancas/<int:charge_id>/desfazer-confirmacao", methods=["POST"])
@login_required
def desfazer_confirmacao(charge_id):
    cobranca = ExpectedCharge.query.get_or_404(charge_id)
    if not cobranca.manually_confirmed:
        flash("Esta cobrança foi conciliada pelo extrato — não é possível desfazer por aqui.", "danger")
        return redirect(request.referrer or url_for("financeiro.conciliacao"))
    cobranca.manually_confirmed = False
    cobranca.confirmed_by_user_id = None
    cobranca.confirmed_at = None
    cobranca.recompute_status()
    db.session.commit()
    flash("Confirmação manual desfeita.", "info")
    return redirect(request.referrer or url_for("financeiro.conciliacao"))


@financeiro_bp.route("/mes-a-mes")
@login_required
def mes_a_mes():
    hoje = date.today()
    ano = request.args.get("ano", type=int) or hoje.year
    mes = request.args.get("mes", type=int) or hoje.month

    if mes < 1:
        mes = 12
        ano -= 1
    elif mes > 12:
        mes = 1
        ano += 1

    inicio_mes = date(ano, mes, 1)
    fim_mes = date(ano + 1, 1, 1) if mes == 12 else date(ano, mes + 1, 1)

    gerar_cobrancas_esperadas(until_date=max(fim_mes, hoje))
    gerar_ocorrencias(until_date=max(fim_mes, hoje))
    atualizar_status_cobrancas()

    cars = Car.query.filter_by(active=True).order_by(Car.plate).all()
    dados_por_carro = []
    for car in cars:
        cobrancas = (
            ExpectedCharge.query.join(RentalAgreement)
            .filter(
                RentalAgreement.car_id == car.id,
                ExpectedCharge.due_date >= inicio_mes,
                ExpectedCharge.due_date < fim_mes,
            )
            .all()
        )
        ocorrencias = (
            RecurringOccurrence.query.join(RecurringItem)
            .filter(
                RecurringItem.car_id == car.id,
                RecurringOccurrence.due_date >= inicio_mes,
                RecurringOccurrence.due_date < fim_mes,
            )
            .all()
        )
        avulsos = AdHocEntry.query.filter(
            AdHocEntry.car_id == car.id,
            AdHocEntry.entry_date >= inicio_mes,
            AdHocEntry.entry_date < fim_mes,
        ).all()

        if cobrancas or ocorrencias or avulsos or car.recurring_items:
            dados_por_carro.append(
                {"car": car, "cobrancas": cobrancas, "ocorrencias": ocorrencias, "avulsos": avulsos}
            )

    aportes = (
        PartnerContributionOccurrence.query.filter(
            PartnerContributionOccurrence.due_date >= inicio_mes,
            PartnerContributionOccurrence.due_date < fim_mes,
        )
        .order_by(PartnerContributionOccurrence.due_date)
        .all()
    )

    avulso_form = AdHocEntryForm()
    avulso_form.car_id.choices = [(c.id, c.plate) for c in cars]

    mes_anterior = (ano, mes - 1) if mes > 1 else (ano - 1, 12)
    mes_seguinte = (ano, mes + 1) if mes < 12 else (ano + 1, 1)

    return render_template(
        "financeiro/mes_a_mes.html",
        ano=ano,
        mes=mes,
        dados_por_carro=dados_por_carro,
        aportes=aportes,
        avulso_form=avulso_form,
        mes_anterior=mes_anterior,
        mes_seguinte=mes_seguinte,
    )


@financeiro_bp.route("/ocorrencias/<int:occurrence_id>/confirmar", methods=["POST"])
@login_required
def confirmar_ocorrencia(occurrence_id):
    ocorrencia = RecurringOccurrence.query.get_or_404(occurrence_id)
    if ocorrencia.status == "paid":
        ocorrencia.status = "pending"
        ocorrencia.paid_date = None
        flash("Ocorrência marcada como pendente novamente.", "info")
    else:
        ocorrencia.status = "paid"
        ocorrencia.paid_date = date.today()
        flash("Ocorrência confirmada.", "success")
        if ocorrencia.item.type == "expense" and ocorrencia.pago_por in SOCIOS:
            flash(f"Registrado como aporte de {ocorrencia.pago_por}.", "info")
    sincronizar_aporte_automatico(ocorrencia)
    db.session.commit()
    return redirect(request.referrer or url_for("financeiro.mes_a_mes"))


@financeiro_bp.route("/ocorrencias/<int:occurrence_id>/valor", methods=["POST"])
@login_required
def editar_valor_ocorrencia(occurrence_id):
    ocorrencia = RecurringOccurrence.query.get_or_404(occurrence_id)
    novo_valor = request.form.get("amount", type=float)
    if novo_valor is None or novo_valor < 0:
        flash("Valor inválido.", "danger")
    else:
        ocorrencia.amount = novo_valor
        sincronizar_aporte_automatico(ocorrencia)
        db.session.commit()
        flash("Valor atualizado.", "success")
    return redirect(request.referrer or url_for("financeiro.mes_a_mes"))


@financeiro_bp.route("/contas-fixas/<int:item_id>/editar", methods=["GET", "POST"])
@login_required
def edit_recurring_item(item_id):
    item = RecurringItem.query.get_or_404(item_id)
    form = RecurringItemForm(obj=item)
    if form.validate_on_submit():
        item.name = form.name.data
        item.amount = form.amount.data
        item.paid_by = form.paid_by.data
        item.type = form.type.data
        item.frequency = form.frequency.data
        item.weekday = (
            int(form.weekday.data) if form.frequency.data == "weekly" and form.weekday.data else None
        )
        item.day_of_month = form.day_of_month.data if form.frequency.data == "monthly" else None
        item.start_date = form.start_date.data
        if form.installments.data:
            item.end_date = data_enesima_parcela(
                item.start_date, item.frequency, item.weekday, item.day_of_month, form.installments.data
            )
        item.notes = form.notes.data
        for ocorrencia in item.occurrences:
            sincronizar_aporte_automatico(ocorrencia)
        db.session.commit()
        flash("Conta fixa atualizada.", "success")
        return redirect(url_for("cars.detail", car_id=item.car_id))
    return render_template("financeiro/contas_fixas_form.html", form=form, car=item.car, item=item)


@financeiro_bp.route("/contas-fixas/<int:item_id>/excluir", methods=["POST"])
@login_required
def delete_recurring_item(item_id):
    item = RecurringItem.query.get_or_404(item_id)
    car_id = item.car_id
    if item.occurrences:
        item.active = False
        flash("Conta fixa possui histórico de ocorrências — foi desativada em vez de excluída.", "info")
    else:
        db.session.delete(item)
        flash("Conta fixa excluída.", "info")
    db.session.commit()
    return redirect(url_for("cars.detail", car_id=car_id))


@financeiro_bp.route("/avulsos/novo", methods=["GET", "POST"])
@login_required
def novo_avulso():
    form = AdHocEntryForm()
    form.car_id.choices = [
        (c.id, c.plate) for c in Car.query.filter_by(active=True).order_by(Car.plate).all()
    ]
    if form.validate_on_submit():
        n = form.installments.data or 1
        datas = (
            datas_das_parcelas(form.entry_date.data, "monthly", None, form.entry_date.data.day, n)
            if n > 1
            else [form.entry_date.data]
        )
        for i, data_parcela in enumerate(datas, start=1):
            descricao = form.description.data if n == 1 else f"{form.description.data} ({i}/{n})"
            db.session.add(
                AdHocEntry(
                    car_id=form.car_id.data,
                    type=form.type.data,
                    description=descricao,
                    amount=form.amount.data,
                    entry_date=data_parcela,
                    created_by_user_id=current_user.id,
                )
            )
        db.session.commit()
        flash("Lançamento avulso registrado." if n == 1 else f"{n} parcelas lançadas.", "success")
        return redirect(
            url_for("financeiro.mes_a_mes", ano=form.entry_date.data.year, mes=form.entry_date.data.month)
        )
    return render_template("financeiro/avulso_form.html", form=form)


@financeiro_bp.route("/aportes")
@login_required
def aportes():
    gerar_ocorrencias()
    itens = PartnerContribution.query.order_by(
        PartnerContribution.active.desc(), PartnerContribution.partner
    ).all()
    total_mensal_ativo = sum((a.amount for a in itens if a.active), 0)
    recebidos = PartnerContributionOccurrence.query.filter_by(status="received").all()
    totais_por_socio = {socio: 0 for socio in SOCIOS}
    for ap in recebidos:
        totais_por_socio[ap.partner] = totais_por_socio.get(ap.partner, 0) + ap.amount
    automaticos = (
        PartnerContributionOccurrence.query.filter(
            PartnerContributionOccurrence.recurring_occurrence_id.isnot(None)
        )
        .order_by(PartnerContributionOccurrence.due_date.desc())
        .limit(50)
        .all()
    )
    return render_template(
        "financeiro/aportes.html",
        itens=itens,
        total_mensal_ativo=total_mensal_ativo,
        totais_por_socio=totais_por_socio,
        automaticos=automaticos,
    )


def _salvar_aporte(aporte, form):
    aporte.partner = form.partner.data
    aporte.amount = form.amount.data
    aporte.day_of_month = form.day_of_month.data
    aporte.start_date = form.start_date.data
    if form.installments.data:
        aporte.end_date = data_enesima_parcela(
            aporte.start_date, "monthly", None, aporte.day_of_month, form.installments.data
        )
    aporte.notes = form.notes.data


@financeiro_bp.route("/aportes/novo", methods=["GET", "POST"])
@login_required
def novo_aporte():
    form = PartnerContributionForm()
    if form.validate_on_submit():
        aporte = PartnerContribution()
        _salvar_aporte(aporte, form)
        db.session.add(aporte)
        db.session.commit()
        flash("Aporte mensal cadastrado.", "success")
        return redirect(url_for("financeiro.aportes"))
    return render_template("financeiro/aporte_form.html", form=form, item=None)


@financeiro_bp.route("/aportes/<int:aporte_id>/editar", methods=["GET", "POST"])
@login_required
def editar_aporte(aporte_id):
    aporte = PartnerContribution.query.get_or_404(aporte_id)
    form = PartnerContributionForm(obj=aporte)
    if form.validate_on_submit():
        _salvar_aporte(aporte, form)
        db.session.commit()
        flash("Aporte atualizado.", "success")
        return redirect(url_for("financeiro.aportes"))
    return render_template("financeiro/aporte_form.html", form=form, item=aporte)


@financeiro_bp.route("/aportes/<int:aporte_id>/excluir", methods=["POST"])
@login_required
def excluir_aporte(aporte_id):
    aporte = PartnerContribution.query.get_or_404(aporte_id)
    if aporte.occurrences:
        aporte.active = False
        flash("Aporte possui histórico — foi desativado em vez de excluído.", "info")
    else:
        db.session.delete(aporte)
        flash("Aporte excluído.", "info")
    db.session.commit()
    return redirect(url_for("financeiro.aportes"))


@financeiro_bp.route("/aportes/ocorrencias/<int:occurrence_id>/confirmar", methods=["POST"])
@login_required
def confirmar_aporte(occurrence_id):
    ocorrencia = PartnerContributionOccurrence.query.get_or_404(occurrence_id)
    if ocorrencia.recurring_occurrence_id:
        flash("Aporte automático — altere pela conta fixa correspondente.", "danger")
        return redirect(request.referrer or url_for("financeiro.mes_a_mes"))
    if ocorrencia.status == "received":
        ocorrencia.status = "pending"
        ocorrencia.received_date = None
        flash("Aporte marcado como pendente novamente.", "info")
    else:
        ocorrencia.status = "received"
        ocorrencia.received_date = date.today()
        flash("Aporte confirmado como recebido.", "success")
    db.session.commit()
    return redirect(request.referrer or url_for("financeiro.mes_a_mes"))


@financeiro_bp.route("/aportes/ocorrencias/<int:occurrence_id>/valor", methods=["POST"])
@login_required
def editar_valor_aporte(occurrence_id):
    ocorrencia = PartnerContributionOccurrence.query.get_or_404(occurrence_id)
    novo_valor = request.form.get("amount", type=float)
    if ocorrencia.recurring_occurrence_id:
        flash("Aporte automático — altere pela conta fixa correspondente.", "danger")
    elif novo_valor is None or novo_valor < 0:
        flash("Valor inválido.", "danger")
    else:
        ocorrencia.amount = novo_valor
        db.session.commit()
        flash("Valor do aporte atualizado.", "success")
    return redirect(request.referrer or url_for("financeiro.mes_a_mes"))


@financeiro_bp.route("/projecao")
@login_required
def projecao():
    meses = request.args.get("meses", type=int) or 6
    if meses not in (6, 12, 24):
        meses = 6
    saldo_atual, linhas = calcular_projecao(meses=meses)
    return render_template("financeiro/projecao.html", saldo_atual=saldo_atual, linhas=linhas, meses=meses)


@financeiro_bp.route("/configuracoes", methods=["GET", "POST"])
@login_required
def configuracoes():
    settings = CashSettings.get()
    form = CashSettingsForm(obj=settings)
    if form.validate_on_submit():
        settings.saldo_inicial = form.saldo_inicial.data
        settings.saldo_data = form.saldo_data.data
        db.session.commit()
        flash("Configurações salvas.", "success")
        return redirect(url_for("dashboard.index"))
    return render_template("financeiro/configuracoes.html", form=form)


@financeiro_bp.route("/importacoes")
@login_required
def importacoes():
    batches = ImportBatch.query.order_by(ImportBatch.imported_at.desc()).all()
    return render_template("financeiro/importacoes.html", batches=batches)


@financeiro_bp.route("/importacoes/<int:batch_id>")
@login_required
def importacao_detalhe(batch_id):
    batch = ImportBatch.query.get_or_404(batch_id)
    transacoes = (
        Transaction.query.filter_by(import_batch_id=batch.id)
        .order_by(Transaction.transaction_date.desc())
        .all()
    )
    return render_template("financeiro/importacao_detalhe.html", batch=batch, transacoes=transacoes)
