from datetime import date

from models import Car, MaintenanceItem, MaintenanceLog


def test_create_item_requires_at_least_one_interval(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()

    resp = auth_client.post(
        f"/manutencao/{car.id}/checklist/novo",
        data={"name": "Troca de óleo", "km_interval": "", "date_interval_days": "", "notes": ""},
        follow_redirects=True,
    )
    assert "Informe ao menos um intervalo".encode() in resp.data
    assert MaintenanceItem.query.count() == 0


def test_create_item_success(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()

    auth_client.post(
        f"/manutencao/{car.id}/checklist/novo",
        data={"name": "Troca de óleo", "km_interval": "10000", "date_interval_days": "", "notes": ""},
        follow_redirects=True,
    )
    item = MaintenanceItem.query.filter_by(car_id=car.id).first()
    assert item is not None
    assert item.km_interval == 10000


def test_checklist_shows_overdue_status(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix", current_km=15000)
    db.session.add(car)
    db.session.commit()
    item = MaintenanceItem(car_id=car.id, name="Troca de óleo", km_interval=10000, last_done_km=0)
    db.session.add(item)
    db.session.commit()

    resp = auth_client.get(f"/manutencao/{car.id}/checklist")
    assert resp.status_code == 200
    assert "Atrasado".encode() in resp.data


def test_registrar_servico_updates_last_done(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix", current_km=15000)
    db.session.add(car)
    db.session.commit()
    item = MaintenanceItem(car_id=car.id, name="Troca de óleo", km_interval=10000, last_done_km=0)
    db.session.add(item)
    db.session.commit()

    auth_client.post(
        f"/manutencao/itens/{item.id}/registrar",
        data={"done_date": "2026-08-03", "done_km": "15000", "cost": "250.00", "notes": "Troca preventiva"},
        follow_redirects=True,
    )
    db.session.refresh(item)
    assert item.last_done_km == 15000
    assert item.last_done_date == date(2026, 8, 3)
    assert MaintenanceLog.query.filter_by(maintenance_item_id=item.id).count() == 1


def test_delete_item_without_logs_hard_deletes(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()
    item = MaintenanceItem(car_id=car.id, name="Troca de óleo", km_interval=10000)
    db.session.add(item)
    db.session.commit()

    auth_client.post(f"/manutencao/itens/{item.id}/excluir", follow_redirects=True)
    assert MaintenanceItem.query.get(item.id) is None


def test_delete_item_with_logs_soft_deactivates(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()
    item = MaintenanceItem(car_id=car.id, name="Troca de óleo", km_interval=10000)
    db.session.add(item)
    db.session.commit()
    log = MaintenanceLog(maintenance_item_id=item.id, done_date=date(2026, 8, 1), done_km=5000)
    db.session.add(log)
    db.session.commit()

    auth_client.post(f"/manutencao/itens/{item.id}/excluir", follow_redirects=True)
    db.session.refresh(item)
    assert item.active is False
    assert MaintenanceItem.query.get(item.id) is not None


def test_alertas_page_lists_overdue_items(auth_client, db):
    car = Car(plate="ABC1D23", model="Onix", current_km=20000)
    db.session.add(car)
    db.session.commit()
    item = MaintenanceItem(car_id=car.id, name="Troca de óleo", km_interval=10000, last_done_km=0)
    db.session.add(item)
    db.session.commit()

    resp = auth_client.get("/manutencao/alertas")
    assert resp.status_code == 200
    assert b"ABC1D23" in resp.data
    assert "Troca de óleo".encode() in resp.data


def test_vehicle_page_components_and_service_with_pdfs(auth_client, db):
    import io
    from models import VehicleService

    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()

    assert auth_client.get(f"/manutencao/{car.id}/veiculo").status_code == 200

    auth_client.post(
        f"/manutencao/{car.id}/veiculo/componentes",
        data={"battery_description": "Moura 60Ah", "tires_description": "175/70 R14",
              "tires_next_change_km": "60000", "battery_next_change_date": "2027-03-01"},
    )
    db.session.refresh(car)
    assert car.battery_description == "Moura 60Ah"
    assert car.tires_next_change_km == 60000
    assert car.battery_next_change_date == date(2027, 3, 1)

    resp = auth_client.post(
        f"/manutencao/{car.id}/veiculo/trocas",
        data={"svc-description": "Pastilhas de freio", "svc-service_date": "2026-10-01",
              "svc-cost": "250.00", "svc-next_change_km": "40000",
              "svc-invoice": (io.BytesIO(b"%PDF-1.4 nota"), "nota.pdf"),
              "svc-payment": (io.BytesIO(b"%PDF-1.4 pgto"), "pgto.pdf")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    s = VehicleService.query.one()
    assert s.invoice_filename and s.payment_filename
    doc = auth_client.get(f"/manutencao/documentos/{s.id}/nota")
    assert doc.status_code == 200 and doc.data.startswith(b"%PDF-")

    auth_client.post(f"/manutencao/trocas/{s.id}/excluir")
    assert VehicleService.query.count() == 0


def test_service_rejects_fake_pdf(auth_client, db):
    import io
    from models import VehicleService

    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()
    auth_client.post(
        f"/manutencao/{car.id}/veiculo/trocas",
        data={"svc-description": "Óleo", "svc-service_date": "2026-10-01",
              "svc-invoice": (io.BytesIO(b"not a pdf"), "x.pdf")},
        content_type="multipart/form-data",
    )
    assert VehicleService.query.count() == 0


def test_google_form_webhook_queues_response_and_is_idempotent(app, auth_client, db):
    import base64
    from models import PendingVehicleService, VehicleService

    app.config["MAINTENANCE_FORMS_TOKEN"] = "test-secret"
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()
    pdf = base64.b64encode(b"%PDF-1.4 comprovante").decode("ascii")
    payload = {
        "response_id": "sheet:tab:row-7",
        "plate": "abc1d23",
        "driver_name": "Motorista",
        "description": "Troca de óleo",
        "service_date": "2026-10-20",
        "service_km": 54000,
        "cost": "189.90",
        "invoice_base64": pdf,
        "battery_description": "Bateria 60Ah",
        "tires_description": "175/70 R14",
        "tires_next_change_km": 70000,
    }

    unauthorized = auth_client.post("/manutencao/api/google-form", json=payload)
    assert unauthorized.status_code == 401

    response = auth_client.post(
        "/manutencao/api/google-form",
        json=payload,
        headers={"Authorization": "Bearer test-secret"},
    )
    assert response.status_code == 201
    assert response.json["status"] == "pending_review"
    pending = PendingVehicleService.query.one()
    assert pending.car_id == car.id
    assert pending.invoice_filename
    assert VehicleService.query.count() == 0

    duplicate = auth_client.post(
        "/manutencao/api/google-form",
        json=payload,
        headers={"Authorization": "Bearer test-secret"},
    )
    assert duplicate.status_code == 200
    assert duplicate.json["status"] == "duplicate"
    assert PendingVehicleService.query.count() == 1

    assert b"Troca de \xc3\xb3leo" in auth_client.get("/manutencao/importacoes").data
    response = auth_client.post(f"/manutencao/importacoes/{pending.id}/aprovar")
    assert response.status_code == 302
    db.session.refresh(car)
    db.session.refresh(pending)
    service = VehicleService.query.one()
    assert pending.status == "approved"
    assert service.invoice_filename == pending.invoice_filename
    assert car.battery_description == "Bateria 60Ah"
    assert car.tires_next_change_km == 70000


def test_google_form_webhook_rejects_bad_data_and_pdf(app, client, db):
    from models import PendingVehicleService

    app.config["MAINTENANCE_FORMS_TOKEN"] = "test-secret"
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()
    headers = {"Authorization": "Bearer test-secret"}
    payload = {
        "response_id": "bad-pdf",
        "plate": car.plate,
        "description": "Troca de óleo",
        "service_date": "2026-10-20",
        "invoice_base64": "bm90IGEgcGRm",
    }
    response = client.post("/manutencao/api/google-form", json=payload, headers=headers)
    assert response.status_code == 400
    assert b"PDF" in response.data
    assert PendingVehicleService.query.count() == 0

    payload["response_id"] = "bad-date"
    payload["invoice_base64"] = ""
    payload["service_date"] = "20/10/2026"
    response = client.post("/manutencao/api/google-form", json=payload, headers=headers)
    assert response.status_code == 400


def test_weekly_inspection_webhook_stores_checklist_and_photos(app, client, auth_client, db):
    import base64
    from models import WeeklyVehicleInspection

    app.config["MAINTENANCE_FORMS_TOKEN"] = "test-secret"
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()

    checklist = {
        "tires_without_damage": "Problema",
        "tire_pressure_checked": "OK",
        "spare_tire_ok": "Não verificado",
        "oil_level_ok": "OK",
        "cooling_ok": "OK",
        "no_apparent_leaks": "OK",
        "no_dashboard_warnings": "OK",
        "brakes_ok": "OK",
        "steering_suspension_ok": "OK",
        "lights_signals_brake_ok": "OK",
        "wipers_ok": "OK",
        "seatbelts_ok": "OK",
        "air_conditioning_ok": "OK",
        "interior_clean": "OK",
        "body_glass_ok": "OK",
        "seats_doors_windows_ok": "OK",
    }
    photo = base64.b64encode(b"\xff\xd8\xfffoto-teste").decode("ascii")
    payload = {
        "response_id": "sheet:weekly:row-2",
        "driver_name": "Motorista",
        "plate": car.plate,
        "inspection_date": "2026-10-25",
        "odometer_km": 60000,
        "next_oil_change_km": 65000,
        "checklist": checklist,
        "safety_issue": True,
        "issue_description": "Bolha no pneu dianteiro",
        "declaration_confirmed": True,
        **{f"photo_{key}_base64": photo for key in (
            "front", "rear", "sides", "dashboard", "interior", "oil_sticker"
        )},
    }
    headers = {"Authorization": "Bearer test-secret"}

    unauthorized = client.post("/manutencao/api/google-form/vistoria-semanal", json=payload)
    assert unauthorized.status_code == 401

    response = client.post(
        "/manutencao/api/google-form/vistoria-semanal", json=payload, headers=headers
    )
    assert response.status_code == 201
    assert response.json["status"] == "registered"
    inspection = WeeklyVehicleInspection.query.one()
    assert inspection.car_id == car.id
    assert inspection.checklist["tires_without_damage"] == "Problema"
    assert inspection.safety_issue is True

    duplicate = client.post(
        "/manutencao/api/google-form/vistoria-semanal", json=payload, headers=headers
    )
    assert duplicate.status_code == 200
    assert duplicate.json["status"] == "duplicate"
    assert WeeklyVehicleInspection.query.count() == 1

    page = auth_client.get("/manutencao/vistorias-semanais")
    assert page.status_code == 200
    assert b"Bolha no pneu dianteiro" in page.data
    assert b"Problema" in page.data
    image = auth_client.get(
        f"/manutencao/vistorias-semanais/{inspection.id}/foto/front"
    )
    assert image.status_code == 200
    assert image.data.startswith(b"\xff\xd8\xff")


def test_weekly_inspection_requires_description_and_all_photos(app, client, db):
    app.config["MAINTENANCE_FORMS_TOKEN"] = "test-secret"
    car = Car(plate="ABC1D23", model="Onix")
    db.session.add(car)
    db.session.commit()
    from models import WeeklyVehicleInspection

    payload = {
        "response_id": "sheet:weekly:row-3",
        "driver_name": "Motorista",
        "plate": car.plate,
        "inspection_date": "2026-10-25",
        "odometer_km": 60000,
        "next_oil_change_km": 65000,
        "checklist": {
            "tires_without_damage": "Problema",
            "tire_pressure_checked": "OK",
            "spare_tire_ok": "OK",
            "oil_level_ok": "OK",
            "cooling_ok": "OK",
            "no_apparent_leaks": "OK",
            "no_dashboard_warnings": "OK",
            "brakes_ok": "OK",
            "steering_suspension_ok": "OK",
            "lights_signals_brake_ok": "OK",
            "wipers_ok": "OK",
            "seatbelts_ok": "OK",
            "air_conditioning_ok": "OK",
            "interior_clean": "OK",
            "body_glass_ok": "OK",
            "seats_doors_windows_ok": "OK",
        },
        "safety_issue": False,
        "issue_description": "",
        "declaration_confirmed": True,
    }
    response = client.post(
        "/manutencao/api/google-form/vistoria-semanal",
        json=payload,
        headers={"Authorization": "Bearer test-secret"},
    )
    assert response.status_code == 400
    assert b"Descreva os problemas" in response.data
    assert WeeklyVehicleInspection.query.count() == 0
