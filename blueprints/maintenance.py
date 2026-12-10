from datetime import date
from datetime import datetime
import base64
import binascii
import hmac
import os
import uuid
from decimal import Decimal, InvalidOperation
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from flask import (
    Blueprint, render_template, redirect, url_for, flash, current_app, send_from_directory, abort,
    jsonify, request,
)
from flask_login import login_required, current_user
from extensions import csrf

from extensions import db
from forms import (
    MaintenanceItemForm, MaintenanceLogForm, VehicleServiceForm, VehicleComponentsForm,
)
from models import (
    Car, MaintenanceItem, MaintenanceLog, PendingVehicleService, VehicleService,
    WeeklyVehicleInspection,
)

maintenance_bp = Blueprint("maintenance", __name__, url_prefix="/manutencao")

COMPONENT_FIELDS = (
    "battery_description", "battery_installed_date", "battery_next_change_date",
    "tires_description", "tires_installed_date", "tires_installed_km",
    "tires_next_change_date", "tires_next_change_km",
)
INSPECTION_ITEMS = (
    ("tires_without_damage", "Pneus sem cortes ou bolhas"),
    ("tire_pressure_checked", "Calibragem verificada"),
    ("spare_tire_ok", "Estepe em boas condições"),
    ("oil_level_ok", "Nível do óleo adequado"),
    ("cooling_ok", "Arrefecimento adequado (motor frio)"),
    ("no_apparent_leaks", "Sem vazamentos aparentes"),
    ("no_dashboard_warnings", "Sem alertas no painel"),
    ("brakes_ok", "Freios funcionando"),
    ("steering_suspension_ok", "Direção e suspensão sem ruídos"),
    ("lights_signals_brake_ok", "Faróis, setas e freio funcionando"),
    ("wipers_ok", "Limpadores funcionando"),
    ("seatbelts_ok", "Cintos funcionando"),
    ("air_conditioning_ok", "Ar-condicionado funcionando"),
    ("interior_clean", "Interior limpo e sem odores"),
    ("body_glass_ok", "Lataria e vidros sem novas avarias"),
    ("seats_doors_windows_ok", "Bancos, portas e vidros funcionando"),
)
INSPECTION_PHOTOS = {
    "front": "photo_front_filename",
    "rear": "photo_rear_filename",
    "sides": "photo_sides_filename",
    "dashboard": "photo_dashboard_filename",
    "interior": "photo_interior_filename",
    "oil_sticker": "photo_oil_sticker_filename",
}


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


def _api_image(valor, campo):
    if not isinstance(valor, str) or not valor:
        raise ValueError(f"Foto obrigatória ausente: {campo}.")
    if len(valor) > 2_100_000:
        raise ValueError(f"A foto {campo} excede o limite de 1,5 MB.")
    try:
        conteudo = base64.b64decode(valor, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError(f"A foto {campo} não está em base64 válido.")
    if len(conteudo) > 1_500_000:
        raise ValueError(f"A foto {campo} excede o limite de 1,5 MB.")
    if conteudo.startswith(b"\x89PNG\r\n\x1a\n"):
        extensao = "png"
    elif conteudo.startswith(b"\xff\xd8\xff"):
        extensao = "jpg"
    elif len(conteudo) >= 12 and conteudo[:4] == b"RIFF" and conteudo[8:12] == b"WEBP":
        extensao = "webp"
    else:
        raise ValueError(f"A foto {campo} precisa ser PNG, JPEG ou WebP.")
    nome = f"{uuid.uuid4().hex}.{extensao}"
    caminho = os.path.join(_pasta_docs(), nome)
    try:
        with open(caminho, "wb") as arquivo:
            arquivo.write(conteudo)
    except OSError:
        _remover_pdf(nome)
        raise
    return nome


def _parse_data(valor, campo, obrigatorio=False):
    if valor in (None, ""):
        if obrigatorio:
            raise ValueError(f"Campo obrigatório: {campo}.")
        return None
    try:
        return date.fromisoformat(valor)
    except (TypeError, ValueError):
        raise ValueError(f"Data inválida em {campo}; use AAAA-MM-DD.")


def _parse_inteiro(valor, campo):
    if valor in (None, ""):
        return None
    try:
        numero = Decimal(str(valor))
        if not numero.is_finite() or numero != numero.to_integral_value():
            raise ValueError
        resultado = int(numero)
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"Valor inválido em {campo}.")
    if resultado < 0 or resultado > 2_147_483_647:
        raise ValueError(f"{campo} precisa estar entre 0 e 2.147.483.647.")
    return resultado


def _api_pdf(valor):
    if valor in (None, ""):
        return None
    if not isinstance(valor, str) or len(valor) > 7_000_000:
        raise ValueError("PDF inválido ou maior que o limite permitido.")
    try:
        conteudo = base64.b64decode(valor, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("O anexo não está em base64 válido.")
    if len(conteudo) > 5 * 1024 * 1024 or not conteudo.startswith(b"%PDF-"):
        raise ValueError("O anexo precisa ser um PDF válido de até 5 MB.")
    nome = f"{uuid.uuid4().hex}.pdf"
    caminho = os.path.join(_pasta_docs(), nome)
    try:
        with open(caminho, "wb") as arquivo:
            arquivo.write(conteudo)
    except OSError:
        _remover_pdf(nome)
        raise
    return nome


@maintenance_bp.route("/")
@login_required
def hub():
    cars = Car.query.filter_by(active=True).order_by(Car.plate).all()
    pendentes = PendingVehicleService.query.filter_by(status="pending").count()
    alertas_vistoria = WeeklyVehicleInspection.query.filter_by(safety_issue=True).count()
    return render_template(
        "maintenance/hub.html",
        cars=cars,
        pendentes=pendentes,
        alertas_vistoria=alertas_vistoria,
    )


@maintenance_bp.route("/api/google-form", methods=["POST"])
@csrf.exempt
def google_form_webhook():
    expected_token = current_app.config.get("MAINTENANCE_FORMS_TOKEN")
    provided_token = request.headers.get("Authorization", "")
    if not expected_token:
        return jsonify(error="Integração de formulário não configurada."), 503
    if not hmac.compare_digest(provided_token, f"Bearer {expected_token}"):
        return jsonify(error="Não autorizado."), 401

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="Envie um objeto JSON válido."), 400
    try:
        response_id = payload.get("response_id")
        plate = payload.get("plate")
        description = payload.get("description")
        if not isinstance(response_id, str) or not response_id.strip() or len(response_id) > 120:
            raise ValueError("response_id é obrigatório.")
        response_id = response_id.strip()
        if not isinstance(plate, str) or not plate.strip():
            raise ValueError("placa é obrigatória.")
        if not isinstance(description, str) or not description.strip() or len(description) > 255:
            raise ValueError("description é obrigatório (máximo 255 caracteres).")
        if PendingVehicleService.query.filter_by(external_response_id=response_id).first():
            return jsonify(status="duplicate"), 200
        car = Car.query.filter(
            db.func.upper(Car.plate) == plate.strip().upper(), Car.active.is_(True)
        ).first()
        if not car:
            raise ValueError(f"Veículo não encontrado para a placa {plate.strip().upper()}.")

        campos_data = (
            "service_date", "next_change_date", "battery_installed_date",
            "battery_next_change_date", "tires_installed_date", "tires_next_change_date",
        )
        datas = {campo: _parse_data(payload.get(campo), campo, campo == "service_date")
                 for campo in campos_data}
        campos_inteiro = ("service_km", "next_change_km", "tires_installed_km", "tires_next_change_km")
        inteiros = {campo: _parse_inteiro(payload.get(campo), campo) for campo in campos_inteiro}
        custo = None
        if payload.get("cost") not in (None, ""):
            try:
                custo = Decimal(str(payload["cost"]))
            except InvalidOperation:
                raise ValueError("Valor inválido em cost.")
            if not custo.is_finite() or custo < 0:
                raise ValueError("cost não pode ser negativo.")
            if custo > Decimal("99999999.99") or custo != custo.quantize(Decimal("0.01")):
                raise ValueError("cost deve ter no máximo duas casas decimais.")
        for campo in ("battery_description", "tires_description", "driver_name", "notes"):
            valor = payload.get(campo)
            if valor is not None and not isinstance(valor, str):
                raise ValueError(f"{campo} deve ser texto.")
        for campo, limite in (("battery_description", 120), ("tires_description", 120),
                              ("driver_name", 120), ("notes", 5000)):
            if len(payload.get(campo) or "") > limite:
                raise ValueError(f"{campo} excede o limite de {limite} caracteres.")

        arquivos = []
        try:
            invoice = _api_pdf(payload.get("invoice_base64"))
            arquivos.append(invoice)
            payment = _api_pdf(payload.get("payment_base64"))
            arquivos.append(payment)
        except ValueError:
            for nome in arquivos:
                _remover_pdf(nome)
            raise

        registro = PendingVehicleService(
            external_response_id=response_id,
            car_id=car.id,
            driver_name=(payload.get("driver_name") or "").strip() or None,
            description=description.strip(),
            service_date=datas["service_date"],
            service_km=inteiros["service_km"],
            cost=custo,
            invoice_filename=invoice,
            payment_filename=payment,
            next_change_date=datas["next_change_date"],
            next_change_km=inteiros["next_change_km"],
            notes=(payload.get("notes") or "").strip() or None,
            **{campo: datas[campo] for campo in campos_data if campo.startswith(("battery_", "tires_"))},
            **{campo: inteiros[campo] for campo in campos_inteiro
               if campo.startswith(("tires_",))},
            battery_description=(payload.get("battery_description") or "").strip() or None,
            tires_description=(payload.get("tires_description") or "").strip() or None,
        )
        db.session.add(registro)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return jsonify(error=str(exc)), 400
    except IntegrityError:
        db.session.rollback()
        for nome in arquivos:
            _remover_pdf(nome)
        if PendingVehicleService.query.filter_by(external_response_id=response_id).first():
            return jsonify(status="duplicate"), 200
        current_app.logger.exception("Falha de integridade ao importar resposta do Google Forms.")
        return jsonify(error="Falha ao registrar a resposta."), 500
    except SQLAlchemyError:
        db.session.rollback()
        for nome in arquivos:
            _remover_pdf(nome)
        current_app.logger.exception("Falha ao importar resposta do Google Forms.")
        return jsonify(error="Falha interna ao processar a resposta."), 500
    except OSError:
        db.session.rollback()
        for nome in arquivos:
            _remover_pdf(nome)
        current_app.logger.exception("Falha ao salvar anexos da resposta do Google Forms.")
        return jsonify(error="Não foi possível salvar os anexos."), 500
    return jsonify(status="pending_review", id=registro.id), 201


@maintenance_bp.route("/api/google-form/vistoria-semanal", methods=["POST"])
@csrf.exempt
def weekly_inspection_webhook():
    expected_token = current_app.config.get("MAINTENANCE_FORMS_TOKEN")
    provided_token = request.headers.get("Authorization", "")
    if not expected_token:
        return jsonify(error="Integração de formulário não configurada."), 503
    if not hmac.compare_digest(provided_token, f"Bearer {expected_token}"):
        return jsonify(error="Não autorizado."), 401

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="Envie um objeto JSON válido."), 400
    response_id = payload.get("response_id")
    if not isinstance(response_id, str) or not response_id.strip() or len(response_id) > 120:
        return jsonify(error="response_id é obrigatório."), 400
    response_id = response_id.strip()
    if WeeklyVehicleInspection.query.filter_by(external_response_id=response_id).first():
        return jsonify(status="duplicate"), 200

    arquivos = []
    try:
        driver_name = payload.get("driver_name")
        plate = payload.get("plate")
        if not isinstance(driver_name, str) or not driver_name.strip() or len(driver_name) > 120:
            raise ValueError("Nome do motorista é obrigatório (máximo 120 caracteres).")
        if not isinstance(plate, str) or not plate.strip() or len(plate) > 20:
            raise ValueError("Placa é obrigatória (máximo 20 caracteres).")
        car = Car.query.filter(
            db.func.upper(Car.plate) == plate.strip().upper(), Car.active.is_(True)
        ).first()
        if not car:
            raise ValueError(f"Veículo ativo não encontrado para a placa {plate.strip().upper()}.")

        inspection_date = _parse_data(payload.get("inspection_date"), "inspection_date", True)
        odometer = _parse_inteiro(payload.get("odometer_km"), "odometer_km")
        next_oil_change = _parse_inteiro(payload.get("next_oil_change_km"), "next_oil_change_km")
        if odometer is None or next_oil_change is None:
            raise ValueError("Quilometragem atual e próxima troca de óleo são obrigatórias.")

        checklist = payload.get("checklist")
        required_items = {key for key, _ in INSPECTION_ITEMS}
        if not isinstance(checklist, dict) or set(checklist) != required_items:
            raise ValueError("Checklist incompleto ou com itens desconhecidos.")
        valid_answers = {"OK", "Problema", "Não verificado"}
        for key, label in INSPECTION_ITEMS:
            if not isinstance(checklist[key], str) or checklist[key] not in valid_answers:
                raise ValueError(f"Resposta inválida no item: {label}.")

        safety_issue = payload.get("safety_issue")
        declaration = payload.get("declaration_confirmed")
        if not isinstance(safety_issue, bool):
            raise ValueError("Informe se há problema que impede o uso seguro.")
        if declaration is not True:
            raise ValueError("A declaração de confirmação é obrigatória.")
        issue_description = payload.get("issue_description", "")
        if not isinstance(issue_description, str) or len(issue_description) > 5000:
            raise ValueError("A descrição dos problemas deve ter no máximo 5.000 caracteres.")
        has_checklist_problem = "Problema" in checklist.values()
        if (safety_issue or has_checklist_problem) and not issue_description.strip():
            raise ValueError("Descreva os problemas informados na vistoria.")

        photos = {}
        try:
            for key, campo_modelo in INSPECTION_PHOTOS.items():
                filename = _api_image(payload.get(f"photo_{key}_base64"), key)
                photos[campo_modelo] = filename
                arquivos.append(filename)
        except ValueError:
            for nome in arquivos:
                _remover_pdf(nome)
            raise

        registro = WeeklyVehicleInspection(
            external_response_id=response_id,
            car_id=car.id,
            driver_name=driver_name.strip(),
            inspection_date=inspection_date,
            odometer_km=odometer,
            next_oil_change_km=next_oil_change,
            checklist=checklist,
            safety_issue=safety_issue,
            issue_description=issue_description.strip() or None,
            declaration_confirmed=True,
            **photos,
        )
        db.session.add(registro)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        for nome in arquivos:
            _remover_pdf(nome)
        return jsonify(error=str(exc)), 400
    except IntegrityError:
        db.session.rollback()
        for nome in arquivos:
            _remover_pdf(nome)
        if WeeklyVehicleInspection.query.filter_by(external_response_id=response_id).first():
            return jsonify(status="duplicate"), 200
        current_app.logger.exception("Falha de integridade ao registrar vistoria semanal.")
        return jsonify(error="Falha ao registrar a vistoria."), 500
    except SQLAlchemyError:
        db.session.rollback()
        for nome in arquivos:
            _remover_pdf(nome)
        current_app.logger.exception("Falha ao registrar vistoria semanal.")
        return jsonify(error="Falha interna ao processar a vistoria."), 500
    except OSError:
        db.session.rollback()
        for nome in arquivos:
            _remover_pdf(nome)
        current_app.logger.exception("Falha ao salvar fotos da vistoria semanal.")
        return jsonify(error="Não foi possível salvar as fotos."), 500
    return jsonify(status="registered", id=registro.id), 201


@maintenance_bp.route("/vistorias-semanais")
@login_required
def weekly_inspections():
    registros = (WeeklyVehicleInspection.query
                 .order_by(WeeklyVehicleInspection.inspection_date.desc(),
                           WeeklyVehicleInspection.submitted_at.desc())
                 .limit(100).all())
    return render_template(
        "maintenance/weekly_inspections.html",
        registros=registros,
        itens=INSPECTION_ITEMS,
    )


@maintenance_bp.route("/vistorias-semanais/<int:inspection_id>/foto/<tipo>")
@login_required
def inspection_photo(inspection_id, tipo):
    registro = WeeklyVehicleInspection.query.get_or_404(inspection_id)
    campo = INSPECTION_PHOTOS.get(tipo)
    nome = getattr(registro, campo) if campo else None
    if not nome:
        abort(404)
    return send_from_directory(_pasta_docs(), nome)


@maintenance_bp.route("/importacoes")
@login_required
def imports():
    pendentes = (PendingVehicleService.query.filter_by(status="pending")
                 .order_by(PendingVehicleService.submitted_at.desc()).all())
    return render_template("maintenance/imports.html", pendentes=pendentes)


@maintenance_bp.route("/importacoes/<int:pending_id>/documento/<tipo>")
@login_required
def pending_document(pending_id, tipo):
    registro = PendingVehicleService.query.get_or_404(pending_id)
    nome = {"nota": registro.invoice_filename, "pagamento": registro.payment_filename}.get(tipo)
    if not nome:
        abort(404)
    return send_from_directory(_pasta_docs(), nome, mimetype="application/pdf")


@maintenance_bp.route("/importacoes/<int:pending_id>/aprovar", methods=["POST"])
@login_required
def approve_import(pending_id):
    registro = PendingVehicleService.query.get_or_404(pending_id)
    if registro.status != "pending":
        flash("Esta resposta já foi revisada.", "warning")
        return redirect(url_for("maintenance.imports"))
    car = registro.car
    db.session.add(VehicleService(
        car_id=car.id,
        description=registro.description,
        service_date=registro.service_date,
        service_km=registro.service_km,
        cost=registro.cost,
        invoice_filename=registro.invoice_filename,
        payment_filename=registro.payment_filename,
        next_change_date=registro.next_change_date,
        next_change_km=registro.next_change_km,
        notes=registro.notes,
        created_by_user_id=current_user.id,
    ))
    for campo in COMPONENT_FIELDS:
        valor = getattr(registro, campo)
        if valor is not None:
            setattr(car, campo, valor)
    registro.status = "approved"
    registro.reviewed_at = datetime.utcnow()
    registro.reviewed_by_user_id = current_user.id
    db.session.commit()
    flash(f"Resposta aprovada e adicionada à manutenção de {car.plate}.", "success")
    return redirect(url_for("maintenance.imports"))


@maintenance_bp.route("/importacoes/<int:pending_id>/rejeitar", methods=["POST"])
@login_required
def reject_import(pending_id):
    registro = PendingVehicleService.query.get_or_404(pending_id)
    if registro.status != "pending":
        flash("Esta resposta já foi revisada.", "warning")
        return redirect(url_for("maintenance.imports"))
    _remover_pdf(registro.invoice_filename)
    _remover_pdf(registro.payment_filename)
    registro.invoice_filename = None
    registro.payment_filename = None
    registro.status = "rejected"
    registro.reviewed_at = datetime.utcnow()
    registro.reviewed_by_user_id = current_user.id
    db.session.commit()
    flash("Resposta rejeitada.", "info")
    return redirect(url_for("maintenance.imports"))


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
