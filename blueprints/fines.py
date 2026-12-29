from datetime import date

from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user

from extensions import db
from forms import FineReviewForm
from models import Car, Driver, Fine

fines_bp = Blueprint("fines", __name__, url_prefix="/multas")


@fines_bp.route("/")
@login_required
def alertas():
    hoje = date.today()
    linhas = []
    for fine in Fine.query.join(Car).order_by(Car.plate, Fine.extracted_data_infracao).all():
        status = fine.status_display(hoje)
        em_aberto = fine.car.active and status not in Fine.STATUS_RESOLVIDOS
        if em_aberto or fine.motorista_deve:
            linhas.append((fine.car, fine, status))
    ultima_consulta = Fine.ultima_consulta()
    linhas.sort(key=lambda x: 0 if x[2] == "vencida" else 1)
    return render_template(
        "fines/alertas.html",
        linhas=linhas,
        ultima_consulta=ultima_consulta,
        consulta_desatualizada=ultima_consulta is None or (hoje - ultima_consulta).days > 7,
    )


@fines_bp.route("/<int:fine_id>/revisar", methods=["GET", "POST"])
@login_required
def revisar(fine_id):
    fine = Fine.query.get_or_404(fine_id)
    form = FineReviewForm(
        confirmed_valor=fine.confirmed_valor if fine.confirmed_valor is not None else fine.extracted_valor,
        confirmed_vencimento=fine.confirmed_vencimento or fine.extracted_vencimento,
        driver_id=fine.driver_id or 0,
        notes=fine.notes,
    )
    pelo_contrato = fine.motorista_pelo_contrato
    form.driver_id.choices = [
        (0, f"Pelo contrato: {pelo_contrato.name if pelo_contrato else 'ninguém nessa data'}")
    ] + [(d.id, d.name) for d in Driver.query.order_by(Driver.name).all()]
    if form.validate_on_submit():
        fine.confirmed_valor = form.confirmed_valor.data
        fine.confirmed_vencimento = form.confirmed_vencimento.data
        fine.driver_id = form.driver_id.data or None
        fine.notes = form.notes.data
        fine.status = "confirmed"
        fine.reviewed_by_user_id = current_user.id
        db.session.commit()
        flash("Multa confirmada.", "success")
        return redirect(url_for("cars.detail", car_id=fine.car_id))
    return render_template("fines/revisar.html", fine=fine, form=form)


@fines_bp.route("/<int:fine_id>/pagar", methods=["POST"])
@login_required
def marcar_paga(fine_id):
    fine = Fine.query.get_or_404(fine_id)
    fine.status = "paga"
    fine.paid_date = date.today()
    db.session.commit()
    flash(f"Multa {fine.numero_ait} marcada como paga.", "success")
    return redirect(request.referrer or url_for("cars.detail", car_id=fine.car_id))


@fines_bp.route("/<int:fine_id>/motorista-acertou", methods=["POST"])
@login_required
def motorista_acertou(fine_id):
    """Marca (ou desmarca) que o motorista acertou a multa: sai do que ele deve,
    sem mexer na situação dela no Detran-DF."""
    fine = Fine.query.get_or_404(fine_id)
    fine.driver_paid_date = None if fine.driver_paid_date else date.today()
    db.session.commit()
    if fine.driver_paid_date:
        flash(f"Multa {fine.numero_ait} acertada pelo motorista.", "success")
    else:
        flash(f"Multa {fine.numero_ait} voltou para o que o motorista deve.", "info")
    return redirect(request.referrer or url_for("fines.alertas"))


@fines_bp.route("/<int:fine_id>/recorrer", methods=["POST"])
@login_required
def marcar_recorrida(fine_id):
    fine = Fine.query.get_or_404(fine_id)
    fine.status = "recorrida"
    if request.form.get("notes"):
        fine.notes = request.form["notes"]
    db.session.commit()
    flash(f"Multa {fine.numero_ait} marcada como recorrida.", "info")
    return redirect(request.referrer or url_for("cars.detail", car_id=fine.car_id))


@fines_bp.route("/<int:fine_id>/rejeitar", methods=["POST"])
@login_required
def rejeitar(fine_id):
    fine = Fine.query.get_or_404(fine_id)
    fine.status = "rejected"
    fine.reviewed_by_user_id = current_user.id
    db.session.commit()
    flash("Registro de multa descartado.", "info")
    return redirect(request.referrer or url_for("cars.detail", car_id=fine.car_id))
