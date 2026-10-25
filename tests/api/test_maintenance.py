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
