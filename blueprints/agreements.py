from flask import Blueprint, render_template, redirect, url_for, flash
from flask_login import login_required
from datetime import date

from extensions import db
from forms import DepositEntryForm, RentalAgreementForm
from importador import cancelar_cobrancas_fora_da_vigencia
from models import Car, DepositEntry, Driver, RentalAgreement

agreements_bp = Blueprint("agreements", __name__)


@agreements_bp.route("/carros/<int:car_id>/contrato/novo", methods=["GET", "POST"])
@login_required
def new_agreement(car_id):
    car = Car.query.get_or_404(car_id)
    form = RentalAgreementForm()
    form.driver_id.choices = [
        (d.id, d.name) for d in Driver.query.filter_by(active=True).order_by(Driver.name).all()
    ]

    if form.validate_on_submit():
        # Encerra o contrato ativo atual, se houver, antes de criar o novo
        atual = car.current_agreement
        if atual:
            atual.end_date = date.today()
            atual.active = False
            cancelar_cobrancas_fora_da_vigencia()

        agreement = RentalAgreement(
            car_id=car.id,
            driver_id=form.driver_id.data,
            amount=form.amount.data,
            discounted_amount=form.discounted_amount.data,
            frequency=form.frequency.data,
            weekday=int(form.weekday.data) if form.frequency.data == "weekly" and form.weekday.data else None,
            day_of_month=form.day_of_month.data if form.frequency.data == "monthly" else None,
            start_date=form.start_date.data,
            valid_until=form.valid_until.data,
            reliability_pct=form.reliability_pct.data or 100,
            deposit_amount=form.deposit_amount.data,
            notes=form.notes.data,
        )
        db.session.add(agreement)
        db.session.commit()
        flash("Contrato de aluguel criado com sucesso.", "success")
        return redirect(url_for("cars.detail", car_id=car.id))

    return render_template("agreements/form.html", form=form, car=car)


@agreements_bp.route("/contratos/<int:agreement_id>/editar", methods=["GET", "POST"])
@login_required
def edit_agreement(agreement_id):
    agreement = RentalAgreement.query.get_or_404(agreement_id)
    form = RentalAgreementForm(obj=agreement)
    form.driver_id.choices = [
        (d.id, d.name) for d in Driver.query.filter_by(active=True).order_by(Driver.name).all()
    ]
    if agreement.driver_id not in dict(form.driver_id.choices):
        form.driver_id.choices.append((agreement.driver_id, agreement.driver.name))

    if form.validate_on_submit():
        agreement.driver_id = form.driver_id.data
        agreement.amount = form.amount.data
        agreement.discounted_amount = form.discounted_amount.data
        agreement.frequency = form.frequency.data
        agreement.weekday = (
            int(form.weekday.data) if form.frequency.data == "weekly" and form.weekday.data else None
        )
        agreement.day_of_month = form.day_of_month.data if form.frequency.data == "monthly" else None
        agreement.start_date = form.start_date.data
        agreement.valid_until = form.valid_until.data
        agreement.reliability_pct = form.reliability_pct.data or 100
        agreement.deposit_amount = form.deposit_amount.data
        agreement.notes = form.notes.data
        if form.end_date.data:
            agreement.end_date = form.end_date.data
            agreement.active = False
        removidas = cancelar_cobrancas_fora_da_vigencia()
        db.session.commit()
        flash("Contrato atualizado com sucesso.", "success")
        if removidas:
            flash(f"{removidas} cobrança(s) sem pagamento fora da vigência removida(s).", "info")
        return redirect(url_for("cars.detail", car_id=agreement.car_id))

    return render_template("agreements/form.html", form=form, car=agreement.car, agreement=agreement)


@agreements_bp.route("/contratos/<int:agreement_id>/encerrar", methods=["POST"])
@login_required
def end_agreement(agreement_id):
    agreement = RentalAgreement.query.get_or_404(agreement_id)
    agreement.end_date = date.today()
    agreement.active = False
    cancelar_cobrancas_fora_da_vigencia()
    db.session.commit()
    flash("Contrato encerrado.", "info")
    return redirect(url_for("cars.detail", car_id=agreement.car_id))


@agreements_bp.route("/contratos/<int:agreement_id>/caucao", methods=["POST"])
@login_required
def add_deposit_entry(agreement_id):
    agreement = RentalAgreement.query.get_or_404(agreement_id)
    form = DepositEntryForm()
    if not form.validate_on_submit():
        erros = "; ".join(f"{form[campo].label.text}: {msgs[0]}" for campo, msgs in form.errors.items())
        flash(f"Caução não lançada. {erros}", "danger")
    elif form.kind.data != "received" and form.amount.data > agreement.caucao_saldo:
        flash(f"Caução não lançada. O saldo é de R$ {agreement.caucao_saldo:.2f}.", "danger")
    else:
        db.session.add(DepositEntry(
            agreement=agreement,
            entry_date=form.entry_date.data,
            kind=form.kind.data,
            amount=form.amount.data,
            reference=form.reference.data,
        ))
        db.session.commit()
        flash("Lançamento da caução gravado.", "success")
    return redirect(url_for("drivers.detail", driver_id=agreement.driver_id))


@agreements_bp.route("/caucao/<int:entry_id>/excluir", methods=["POST"])
@login_required
def delete_deposit_entry(entry_id):
    entry = DepositEntry.query.get_or_404(entry_id)
    agreement = entry.agreement
    if entry.kind == "received" and entry.amount > agreement.caucao_saldo:
        flash("Exclua antes os lançamentos que usaram esse valor da caução.", "danger")
    else:
        db.session.delete(entry)
        db.session.commit()
        flash("Lançamento da caução excluído.", "info")
    return redirect(url_for("drivers.detail", driver_id=agreement.driver_id))
