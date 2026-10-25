from datetime import date
import os
import uuid

from flask import (
    Blueprint, render_template, redirect, url_for, flash, current_app, send_from_directory, abort,
)
from flask_login import login_required, current_user

from extensions import db
from forms import (
    MaintenanceItemForm, MaintenanceLogForm, VehicleServiceForm, VehicleComponentsForm,
)
from models import Car, MaintenanceItem, MaintenanceLog, VehicleService

maintenance_bp = Blueprint("maintenance", __name__, url_prefix="/manutencao")

COMPONENT_FIELDS = (
    "battery_description", "battery_installed_date", "battery_next_change_date",
    "tires_description", "tires_installed_date", "tires_installed_km",
    "tires_next_change_date", "tires_next_change_km",
)


def _pasta_docs():
    pasta = os.path.join(current_app.config["UPLOAD_FOLDER"], "manutencao")
    os.makedirs(pasta, exist_ok=True)
    return pasta


def _salvar_pdf(arquivo):
    """Salva o PDF com nome aleatório; retorna None se não houver arquivo
    e levanta ValueError se o conteúdo não for realmente um PDF."""
    if not arquivo or not getattr(arquivo, "filename", ""):
        return None
    if arquivo.read(5) != b"%PDF-":
        raise ValueError("O arquivo enviado não é um PDF válido.")
    arquivo.seek(0)
    nome = f"{uuid.uuid4().hex}.pdf"
    arquivo.save(os.path.join(_pasta_docs(), nome))
    return nome


def _remover_pdf(nome):
    if nome:
        try:
            os.remove(os.path.join(_pasta_docs(), nome))
        except OSError:
            pass


@maintenance_bp.route("/")
@login_required
def hub():
    cars = Car.query.filter_by(active=True).order_by(Car.plate).all()
    return render_template("maintenance/hub.html", cars=cars)


@maintenance_bp.route("/<int:car_id>/veiculo", methods=["GET", "POST"])
@login_required
def vehicle(car_id):
    car = Car.query.get_or_404(car_id)
    components_form = VehicleComponentsForm(obj=car)
    service_form = VehicleServiceForm(prefix="svc")
    return render_template(
        "maintenance/vehicle.html",
        car=car,
        components_form=components_form,
        service_form=service_form,
        hoje=date.today(),
    )


@maintenance_bp.route("/<int:car_id>/veiculo/componentes", methods=["POST"])
@login_required
def save_components(car_id):
    car = Car.query.get_or_404(car_id)
    form = VehicleComponentsForm()
    if form.validate_on_submit():
        for campo in COMPONENT_FIELDS:
            setattr(car, campo, getattr(form, campo).data or None)
        db.session.commit()
        flash("Bateria e pneus atualizados.", "success")
    else:
        flash("Não foi possível salvar bateria e pneus — confira os dados.", "danger")
    return redirect(url_for("maintenance.vehicle", car_id=car.id))


@maintenance_bp.route("/<int:car_id>/veiculo/trocas", methods=["POST"])
@login_required
def add_service(car_id):
    car = Car.query.get_or_404(car_id)
    form = VehicleServiceForm(prefix="svc")
    if form.validate_on_submit():
        salvos = []
        try:
            invoice = _salvar_pdf(form.invoice.data)
            salvos.append(invoice)
            payment = _salvar_pdf(form.payment.data)
            salvos.append(payment)
        except ValueError as exc:
            for nome in salvos:
                _remover_pdf(nome)
            flash(str(exc), "danger")
            return redirect(url_for("maintenance.vehicle", car_id=car.id))
        db.session.add(VehicleService(
            car_id=car.id,
            description=form.description.data,
            service_date=form.service_date.data,
            service_km=form.service_km.data,
            cost=form.cost.data,
            invoice_filename=invoice,
            payment_filename=payment,
            next_change_date=form.next_change_date.data,
            next_change_km=form.next_change_km.data,
            notes=form.notes.data,
            created_by_user_id=current_user.id,
        ))
        db.session.commit()
        flash("Troca registrada.", "success")
    else:
        erros = "; ".join(m for msgs in form.errors.values() for m in msgs)
        flash(f"Não foi possível registrar a troca — {erros}", "danger")
    return redirect(url_for("maintenance.vehicle", car_id=car.id))


@maintenance_bp.route("/trocas/<int:service_id>/excluir", methods=["POST"])
@login_required
def delete_service(service_id):
    servico = VehicleService.query.get_or_404(service_id)
    car_id = servico.car_id
    _remover_pdf(servico.invoice_filename)
    _remover_pdf(servico.payment_filename)
    db.session.delete(servico)
    db.session.commit()
    flash("Troca excluída.", "info")
    return redirect(url_for("maintenance.vehicle", car_id=car_id))


@maintenance_bp.route("/documentos/<int:service_id>/<tipo>")
@login_required
def service_document(service_id, tipo):
    servico = VehicleService.query.get_or_404(service_id)
    nome = {"nota": servico.invoice_filename, "pagamento": servico.payment_filename}.get(tipo)
    if not nome:
        abort(404)
    return send_from_directory(_pasta_docs(), nome, mimetype="application/pdf")


@maintenance_bp.route("/<int:car_id>/checklist")
@login_required
def checklist(car_id):
    car = Car.query.get_or_404(car_id)
    itens = MaintenanceItem.query.filter_by(car_id=car.id, active=True).all()
    hoje = date.today()
    itens_com_status = [(item, item.status_alerta(car.current_km, hoje)) for item in itens]
    log_form = MaintenanceLogForm()
    return render_template(
        "maintenance/checklist.html", car=car, itens_com_status=itens_com_status, log_form=log_form
    )


@maintenance_bp.route("/<int:car_id>/checklist/novo", methods=["GET", "POST"])
@login_required
def new_item(car_id):
    car = Car.query.get_or_404(car_id)
    form = MaintenanceItemForm()
    if form.validate_on_submit():
        if not form.km_interval.data and not form.date_interval_days.data:
            flash("Informe ao menos um intervalo (KM ou dias).", "danger")
        else:
            item = MaintenanceItem(
                car_id=car.id,
                name=form.name.data,
                km_interval=form.km_interval.data,
                date_interval_days=form.date_interval_days.data,
                notes=form.notes.data,
            )
            db.session.add(item)
            db.session.commit()
            flash("Item de manutenção criado.", "success")
            return redirect(url_for("maintenance.checklist", car_id=car.id))
    return render_template("maintenance/item_form.html", form=form, car=car, item=None)


@maintenance_bp.route("/itens/<int:item_id>/editar", methods=["GET", "POST"])
@login_required
def edit_item(item_id):
    item = MaintenanceItem.query.get_or_404(item_id)
    form = MaintenanceItemForm(obj=item)
    if form.validate_on_submit():
        if not form.km_interval.data and not form.date_interval_days.data:
            flash("Informe ao menos um intervalo (KM ou dias).", "danger")
        else:
            item.name = form.name.data
            item.km_interval = form.km_interval.data
            item.date_interval_days = form.date_interval_days.data
            item.notes = form.notes.data
            db.session.commit()
            flash("Item de manutenção atualizado.", "success")
            return redirect(url_for("maintenance.checklist", car_id=item.car_id))
    return render_template("maintenance/item_form.html", form=form, car=item.car, item=item)


@maintenance_bp.route("/itens/<int:item_id>/excluir", methods=["POST"])
@login_required
def delete_item(item_id):
    item = MaintenanceItem.query.get_or_404(item_id)
    car_id = item.car_id
    if item.logs:
        item.active = False
        flash("Item possui histórico de serviços — foi desativado em vez de excluído.", "info")
    else:
        db.session.delete(item)
        flash("Item de manutenção excluído.", "info")
    db.session.commit()
    return redirect(url_for("maintenance.checklist", car_id=car_id))


@maintenance_bp.route("/itens/<int:item_id>/registrar", methods=["POST"])
@login_required
def registrar_servico(item_id):
    item = MaintenanceItem.query.get_or_404(item_id)
    form = MaintenanceLogForm()
    if form.validate_on_submit():
        log = MaintenanceLog(
            maintenance_item_id=item.id,
            done_date=form.done_date.data,
            done_km=form.done_km.data,
            cost=form.cost.data,
            notes=form.notes.data,
            created_by_user_id=current_user.id,
        )
        db.session.add(log)
        item.last_done_date = form.done_date.data
        item.last_done_km = form.done_km.data
        db.session.commit()
        flash("Serviço registrado.", "success")
    else:
        flash("Não foi possível registrar o serviço — confira os dados.", "danger")
    return redirect(url_for("maintenance.checklist", car_id=item.car_id))


@maintenance_bp.route("/alertas")
@login_required
def alertas():
    hoje = date.today()
    linhas = []
    for car in Car.query.filter_by(active=True).all():
        for item in MaintenanceItem.query.filter_by(car_id=car.id, active=True).all():
            status = item.status_alerta(car.current_km, hoje)
            if status in ("atencao", "atrasado"):
                linhas.append((car, item, status))
    linhas.sort(key=lambda x: 0 if x[2] == "atrasado" else 1)
    return render_template("maintenance/alertas.html", linhas=linhas)
