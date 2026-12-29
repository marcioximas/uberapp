from datetime import datetime, date, timedelta
from decimal import Decimal

from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

from extensions import db

# Janelas de tolerância da conciliação financeira (em dias)
TOLERANCIA_DIAS = 5
CARENCIA_MISSING_DIAS = 30

# Antecedência do aviso de contrato perto de vencer (em dias)
DIAS_AVISO_VALIDADE = 15

# Limiar de "atenção" nos alertas de manutenção (fração do intervalo)
LIMIAR_ATENCAO = 0.9


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    name = db.Column(db.String(120))
    active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_active(self):
        return self.active


class Car(db.Model):
    __tablename__ = "cars"

    id = db.Column(db.Integer, primary_key=True)
    plate = db.Column(db.String(20), unique=True, nullable=False)
    model = db.Column(db.String(120))
    year = db.Column(db.Integer)
    renavam = db.Column(db.String(20))
    chassi = db.Column(db.String(30))  # usado na consulta de débitos/multas do Detran-DF
    current_km = db.Column(db.Float, default=0, nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    battery_description = db.Column(db.String(120))
    battery_installed_date = db.Column(db.Date)
    battery_next_change_date = db.Column(db.Date)
    tires_description = db.Column(db.String(120))
    tires_installed_date = db.Column(db.Date)
    tires_installed_km = db.Column(db.Integer)
    tires_next_change_date = db.Column(db.Date)
    tires_next_change_km = db.Column(db.Integer)

    services = db.relationship(
        "VehicleService",
        back_populates="car",
        order_by="VehicleService.service_date.desc()",
        cascade="all, delete-orphan",
    )
    rental_agreements = db.relationship(
        "RentalAgreement", back_populates="car", order_by="RentalAgreement.start_date.desc()"
    )
    maintenance_items = db.relationship("MaintenanceItem", back_populates="car")
    gps_readings = db.relationship(
        "GPSReading", back_populates="car", order_by="GPSReading.created_at.desc()"
    )
    fines = db.relationship(
        "Fine", back_populates="car", order_by="Fine.extracted_vencimento.desc()"
    )

    @property
    def current_agreement(self):
        for agreement in self.rental_agreements:
            if agreement.active and agreement.end_date is None:
                return agreement
        return None

    def __repr__(self):
        return f"<Car {self.plate}>"


class Driver(db.Model):
    __tablename__ = "drivers"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(30))
    document = db.Column(db.String(20))
    payer_names = db.Column(db.String(255))
    # outras pessoas/contas que pagam por ele, separadas por vírgula (ver identificacao.py)
    active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    rental_agreements = db.relationship(
        "RentalAgreement", back_populates="driver", order_by="RentalAgreement.start_date.desc()"
    )

    def __repr__(self):
        return f"<Driver {self.name}>"


class RentalAgreement(db.Model):
    __tablename__ = "rental_agreements"

    id = db.Column(db.Integer, primary_key=True)
    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)
    driver_id = db.Column(db.Integer, db.ForeignKey("drivers.id"), nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    discounted_amount = db.Column(db.Numeric(10, 2))
    # valor cobrado se o motorista pagar em dia/adiantado; usado como alternativa
    # válida ao conciliar automaticamente as transações do extrato
    frequency = db.Column(db.String(10), nullable=False)  # "weekly" | "monthly"
    weekday = db.Column(db.Integer)  # 0=Monday, para frequency == weekly
    day_of_month = db.Column(db.Integer)  # 1-28, para frequency == monthly
    start_date = db.Column(db.Date, nullable=False)
    valid_until = db.Column(db.Date)  # validade prevista; vazio = prazo indeterminado
    end_date = db.Column(db.Date)  # data em que foi de fato encerrado
    active = db.Column(db.Boolean, default=True, nullable=False)
    notes = db.Column(db.Text)
    reliability_pct = db.Column(db.Integer, default=100, nullable=False)
    # % usado só na projeção de caixa, para ponderar motoristas que atrasam
    deposit_amount = db.Column(db.Numeric(10, 2))  # caução prevista no contrato
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    car = db.relationship("Car", back_populates="rental_agreements")
    driver = db.relationship("Driver", back_populates="rental_agreements")
    expected_charges = db.relationship(
        "ExpectedCharge", back_populates="agreement", order_by="ExpectedCharge.due_date"
    )
    deposit_entries = db.relationship(
        "DepositEntry",
        back_populates="agreement",
        order_by="DepositEntry.entry_date, DepositEntry.id",
        cascade="all, delete-orphan",
    )

    def caucao(self, *tipos):
        """Soma dos lançamentos de caução dos tipos pedidos (ver DepositEntry)."""
        return sum((Decimal(e.amount) for e in self.deposit_entries if e.kind in tipos), Decimal("0"))

    @property
    def caucao_saldo(self):
        """Quanto da caução ainda está com a frota."""
        return self.caucao("received") - self.caucao("used", "returned")

    @property
    def caucao_falta(self):
        """Quanto falta o motorista pagar da caução do contrato."""
        return max(Decimal(self.deposit_amount or 0) - self.caucao("received"), Decimal("0"))

    @classmethod
    def vencendo(cls, today=None):
        """Contratos ativos já vencidos ou que vencem nos próximos DIAS_AVISO_VALIDADE dias."""
        limite = (today or date.today()) + timedelta(days=DIAS_AVISO_VALIDADE)
        return (
            cls.query.filter(cls.active.is_(True), cls.valid_until <= limite)
            .order_by(cls.valid_until)
            .all()
        )

    def __repr__(self):
        return f"<RentalAgreement car={self.car_id} driver={self.driver_id} amount={self.amount}>"


class DepositEntry(db.Model):
    """Movimento da caução de um contrato: pago pelo motorista, usado para abater
    algo (multa, reparo, aluguel) ou devolvido. Não entra em nenhuma outra conta."""

    __tablename__ = "deposit_entries"

    KINDS = {"received": "Pago pelo motorista", "used": "Usado", "returned": "Devolvido"}

    id = db.Column(db.Integer, primary_key=True)
    rental_agreement_id = db.Column(db.Integer, db.ForeignKey("rental_agreements.id"), nullable=False)
    entry_date = db.Column(db.Date, nullable=False)
    kind = db.Column(db.String(10), nullable=False)  # chave de KINDS
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    reference = db.Column(db.String(255))  # comprovante ou motivo, ex.: "PIX 23/11, extrato Itaú"
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    agreement = db.relationship("RentalAgreement", back_populates="deposit_entries")


class ExpectedCharge(db.Model):
    __tablename__ = "expected_charges"
    __table_args__ = (
        db.UniqueConstraint("rental_agreement_id", "due_date", name="uq_agreement_due_date"),
    )

    id = db.Column(db.Integer, primary_key=True)
    rental_agreement_id = db.Column(
        db.Integer, db.ForeignKey("rental_agreements.id"), nullable=False
    )
    due_date = db.Column(db.Date, nullable=False)
    amount_expected = db.Column(db.Numeric(10, 2), nullable=False)
    status = db.Column(db.String(15), nullable=False, default="pending")
    # "pending" | "matched" | "late" | "missing"
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    notified_at = db.Column(db.DateTime)
    notified_count = db.Column(db.Integer, default=0, nullable=False)
    manually_confirmed = db.Column(db.Boolean, default=False, nullable=False)
    confirmed_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    confirmed_at = db.Column(db.DateTime)

    agreement = db.relationship("RentalAgreement", back_populates="expected_charges")
    allocations = db.relationship(
        "PaymentAllocation", back_populates="expected_charge", cascade="all, delete-orphan"
    )
    confirmed_by = db.relationship("User")

    @property
    def valor_pago(self):
        """Quanto já entrou pelo extrato (não inclui confirmação manual)."""
        return sum((Decimal(a.amount) for a in self.allocations), Decimal("0"))

    @property
    def restante(self):
        """Quanto falta receber, descontando o abatimento por pagamento em dia."""
        abatido = sum((Decimal(a.discount or 0) for a in self.allocations), Decimal("0"))
        return max(Decimal(self.amount_expected) - self.valor_pago - abatido, Decimal("0"))

    def recompute_status(self, today=None):
        """Atualiza o status com base na data de hoje, se ainda não estiver conciliado."""
        if self.manually_confirmed or self.restante <= 0:
            self.status = "matched"
            return
        today = today or date.today()
        dias_atraso = (today - self.due_date).days
        if dias_atraso > CARENCIA_MISSING_DIAS:
            self.status = "missing"
        elif dias_atraso > TOLERANCIA_DIAS:
            self.status = "late"
        else:
            self.status = "pending"

    def __repr__(self):
        return f"<ExpectedCharge agreement={self.rental_agreement_id} due={self.due_date} {self.status}>"


class ImportBatch(db.Model):
    __tablename__ = "import_batches"

    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(255))
    imported_at = db.Column(db.DateTime, default=datetime.utcnow)
    imported_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    row_count = db.Column(db.Integer, default=0)
    skipped_row_count = db.Column(db.Integer, default=0)

    transactions = db.relationship("Transaction", back_populates="import_batch")
    imported_by = db.relationship("User")

    def __repr__(self):
        return f"<ImportBatch {self.filename} ({self.row_count} linhas)>"


class Transaction(db.Model):
    __tablename__ = "transactions"

    id = db.Column(db.Integer, primary_key=True)
    import_batch_id = db.Column(db.Integer, db.ForeignKey("import_batches.id"), nullable=False)
    transaction_date = db.Column(db.Date, nullable=False)
    description = db.Column(db.String(500))
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    raw_row = db.Column(db.Text)
    status = db.Column(db.String(15), nullable=False, default="unmatched")
    # "unmatched" | "matched" | "ignored"
    matched_car_id = db.Column(db.Integer, db.ForeignKey("cars.id"))
    matched_by = db.Column(db.String(10))  # "auto" | "manual"
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    import_batch = db.relationship("ImportBatch", back_populates="transactions")
    allocations = db.relationship(
        "PaymentAllocation", back_populates="transaction", cascade="all, delete-orphan"
    )
    matched_car = db.relationship("Car")

    @property
    def restante(self):
        """Quanto deste pagamento ainda não foi usado para quitar cobranças."""
        usado = sum((Decimal(a.amount) for a in self.allocations), Decimal("0"))
        return Decimal(self.amount) - usado

    def __repr__(self):
        return f"<Transaction {self.transaction_date} {self.amount} {self.status}>"


class PaymentAllocation(db.Model):
    """Parte de um pagamento do extrato usada para quitar (toda ou em parte) uma cobrança."""

    __tablename__ = "payment_allocations"
    __table_args__ = (
        db.UniqueConstraint("transaction_id", "expected_charge_id", name="uq_alloc_tx_charge"),
    )

    id = db.Column(db.Integer, primary_key=True)
    transaction_id = db.Column(db.Integer, db.ForeignKey("transactions.id"), nullable=False)
    expected_charge_id = db.Column(
        db.Integer, db.ForeignKey("expected_charges.id"), nullable=False
    )
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    discount = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    # abatimento por pagar em dia (contrato com valor com desconto)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    transaction = db.relationship("Transaction", back_populates="allocations")
    expected_charge = db.relationship("ExpectedCharge", back_populates="allocations")

    def __repr__(self):
        return f"<PaymentAllocation tx={self.transaction_id} charge={self.expected_charge_id} {self.amount}>"


class MaintenanceItem(db.Model):
    __tablename__ = "maintenance_items"

    id = db.Column(db.Integer, primary_key=True)
    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    km_interval = db.Column(db.Integer)
    date_interval_days = db.Column(db.Integer)
    last_done_km = db.Column(db.Integer)
    last_done_date = db.Column(db.Date)
    active = db.Column(db.Boolean, default=True, nullable=False)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    car = db.relationship("Car", back_populates="maintenance_items")
    logs = db.relationship(
        "MaintenanceLog", back_populates="item", order_by="MaintenanceLog.done_date.desc()"
    )

    def _status_km(self, current_km):
        if not self.km_interval:
            return None
        desde_ultimo = current_km - (self.last_done_km or 0)
        if desde_ultimo >= self.km_interval:
            return "atrasado"
        if desde_ultimo >= self.km_interval * LIMIAR_ATENCAO:
            return "atencao"
        return "ok"

    def _status_data(self, today=None):
        if not self.date_interval_days:
            return None
        today = today or date.today()
        referencia = self.last_done_date or self.created_at.date()
        dias_desde_ultimo = (today - referencia).days
        if dias_desde_ultimo >= self.date_interval_days:
            return "atrasado"
        if dias_desde_ultimo >= self.date_interval_days * LIMIAR_ATENCAO:
            return "atencao"
        return "ok"

    def status_alerta(self, current_km, today=None):
        """Retorna 'ok' | 'atencao' | 'atrasado', o pior entre os critérios configurados."""
        ordem = {"ok": 0, "atencao": 1, "atrasado": 2}
        candidatos = [
            s
            for s in (self._status_km(current_km), self._status_data(today))
            if s is not None
        ]
        if not candidatos:
            return "ok"
        return max(candidatos, key=lambda s: ordem[s])

    def __repr__(self):
        return f"<MaintenanceItem {self.name} car={self.car_id}>"


class MaintenanceLog(db.Model):
    __tablename__ = "maintenance_logs"

    id = db.Column(db.Integer, primary_key=True)
    maintenance_item_id = db.Column(
        db.Integer, db.ForeignKey("maintenance_items.id"), nullable=False
    )
    done_date = db.Column(db.Date, nullable=False)
    done_km = db.Column(db.Integer, nullable=False)
    cost = db.Column(db.Numeric(10, 2))
    notes = db.Column(db.Text)
    created_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    item = db.relationship("MaintenanceItem", back_populates="logs")
    created_by = db.relationship("User")

    def __repr__(self):
        return f"<MaintenanceLog item={self.maintenance_item_id} {self.done_date}>"


class VehicleService(db.Model):
    """Troca/serviço feito no veículo, com comprovantes em PDF e previsão da próxima."""

    __tablename__ = "vehicle_services"

    id = db.Column(db.Integer, primary_key=True)
    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)
    description = db.Column(db.String(255), nullable=False)
    service_date = db.Column(db.Date, nullable=False)
    service_km = db.Column(db.Integer)
    cost = db.Column(db.Numeric(10, 2))
    invoice_filename = db.Column(db.String(255))
    payment_filename = db.Column(db.String(255))
    next_change_date = db.Column(db.Date)
    next_change_km = db.Column(db.Integer)
    notes = db.Column(db.Text)
    created_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    car = db.relationship("Car", back_populates="services")
    created_by = db.relationship("User")


class PendingVehicleService(db.Model):
    __tablename__ = "pending_vehicle_services"

    id = db.Column(db.Integer, primary_key=True)
    external_response_id = db.Column(db.String(120), unique=True, nullable=False)
    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)
    driver_name = db.Column(db.String(120))
    description = db.Column(db.String(255), nullable=False)
    service_date = db.Column(db.Date, nullable=False)
    service_km = db.Column(db.Integer)
    cost = db.Column(db.Numeric(10, 2))
    invoice_filename = db.Column(db.String(255))
    payment_filename = db.Column(db.String(255))
    next_change_date = db.Column(db.Date)
    next_change_km = db.Column(db.Integer)
    notes = db.Column(db.Text)
    battery_description = db.Column(db.String(120))
    battery_installed_date = db.Column(db.Date)
    battery_next_change_date = db.Column(db.Date)
    tires_description = db.Column(db.String(120))
    tires_installed_date = db.Column(db.Date)
    tires_installed_km = db.Column(db.Integer)
    tires_next_change_date = db.Column(db.Date)
    tires_next_change_km = db.Column(db.Integer)
    status = db.Column(db.String(20), nullable=False, default="pending")
    submitted_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    reviewed_at = db.Column(db.DateTime)
    reviewed_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"))

    car = db.relationship("Car")
    reviewed_by = db.relationship("User")


class WeeklyVehicleInspection(db.Model):
    __tablename__ = "weekly_vehicle_inspections"

    id = db.Column(db.Integer, primary_key=True)
    external_response_id = db.Column(db.String(120), unique=True, nullable=False)
    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)
    driver_name = db.Column(db.String(120), nullable=False)
    inspection_date = db.Column(db.Date, nullable=False)
    odometer_km = db.Column(db.Integer, nullable=False)
    next_oil_change_km = db.Column(db.Integer, nullable=False)
    checklist = db.Column(db.JSON, nullable=False)
    safety_issue = db.Column(db.Boolean, nullable=False)
    issue_description = db.Column(db.Text)
    photo_front_filename = db.Column(db.String(255), nullable=False)
    photo_rear_filename = db.Column(db.String(255), nullable=False)
    photo_sides_filename = db.Column(db.String(255), nullable=False)
    photo_dashboard_filename = db.Column(db.String(255), nullable=False)
    photo_interior_filename = db.Column(db.String(255), nullable=False)
    photo_oil_sticker_filename = db.Column(db.String(255), nullable=False)
    declaration_confirmed = db.Column(db.Boolean, nullable=False)
    submitted_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    car = db.relationship("Car")


class GPSReading(db.Model):
    __tablename__ = "gps_readings"

    id = db.Column(db.Integer, primary_key=True)
    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)
    image_filename = db.Column(db.String(255), nullable=False)

    extracted_km = db.Column(db.Float)
    extracted_max_speed = db.Column(db.Integer)
    extracted_moving_time_minutes = db.Column(db.Integer)
    raw_ai_response = db.Column(db.Text)
    confidence_note = db.Column(db.Text)

    status = db.Column(db.String(15), nullable=False, default="pending_review")
    # "pending_review" | "confirmed" | "rejected"

    confirmed_km = db.Column(db.Float)
    confirmed_max_speed = db.Column(db.Integer)
    confirmed_moving_time_minutes = db.Column(db.Integer)
    reading_date = db.Column(db.Date)

    reviewed_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    car = db.relationship("Car", back_populates="gps_readings")
    reviewed_by = db.relationship("User")

    def __repr__(self):
        return f"<GPSReading car={self.car_id} {self.status}>"


class Fine(db.Model):
    """Multa raspada da consulta de débitos do Detran-DF (ver detran_df.py).

    Segue o mesmo padrão de GPSReading: campos extracted_* guardam o dado
    bruto vindo da raspagem; confirmed_valor/confirmed_vencimento/notes são
    correções humanas que uma nova raspagem (upsert_fine, em fines.py) nunca
    sobrescreve, junto com status/notes/paid_date.
    """

    __tablename__ = "fines"
    __table_args__ = (
        db.UniqueConstraint("car_id", "numero_ait", name="uq_fine_car_ait"),
    )

    # status em que não há mais nada a fazer: some dos alertas de multa pendente
    STATUS_RESOLVIDOS = ("paga", "recorrida", "rejected", "baixada")

    id = db.Column(db.Integer, primary_key=True)
    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)
    numero_ait = db.Column(db.String(30), nullable=False)  # nº do Auto de Infração — chave natural

    extracted_data_infracao = db.Column(db.Date)
    extracted_local = db.Column(db.String(255))
    extracted_descricao = db.Column(db.String(255))
    extracted_valor = db.Column(db.Numeric(10, 2))
    extracted_vencimento = db.Column(db.Date)
    extracted_pontos = db.Column(db.Integer)
    extracted_orgao_status = db.Column(db.String(60))  # texto cru do status no site do Detran
    raw_response = db.Column(db.Text)  # JSON bruto da consulta, para depuração
    consulted_at = db.Column(db.DateTime)  # quando essa raspagem específica ocorreu

    confirmed_valor = db.Column(db.Numeric(10, 2))
    confirmed_vencimento = db.Column(db.Date)
    notes = db.Column(db.Text)

    status = db.Column(db.String(15), nullable=False, default="pending_review")
    # "pending_review" | "confirmed" | "paga" | "recorrida" | "rejected"
    # | "baixada" (o Detran-DF deixou de listar; ver fines.baixar_ausentes)
    reviewed_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    paid_date = db.Column(db.Date)
    driver_id = db.Column(db.Integer, db.ForeignKey("drivers.id", name="fk_fines_driver_id"))
    # motorista escolhido à mão; vazio = quem tinha contrato na data da infração
    driver_paid_date = db.Column(db.Date)  # quando o motorista acertou a multa com a frota
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    car = db.relationship("Car", back_populates="fines")
    driver = db.relationship("Driver")
    reviewed_by = db.relationship("User")

    @property
    def motorista_pelo_contrato(self):
        """Quem tinha contrato do carro na data da infração, ou None."""
        dia = self.extracted_data_infracao
        if not dia:
            return None
        contratos = [
            ag for ag in self.car.rental_agreements
            if ag.start_date <= dia and (ag.end_date is None or dia <= ag.end_date)
        ]
        return max(contratos, key=lambda ag: ag.start_date).driver if contratos else None

    @property
    def motorista(self):
        return self.driver or self.motorista_pelo_contrato

    @property
    def motorista_deve(self):
        """True enquanto o motorista não acertou a multa com a frota. Independe de ela
        já estar quitada no Detran-DF: se a frota pagou, ele ainda precisa reembolsar."""
        return (
            self.status not in ("recorrida", "rejected")
            and self.driver_paid_date is None
            and self.motorista is not None
        )

    @classmethod
    def ultima_consulta(cls):
        """Data (horário de Brasília) da última consulta gravada, ou None."""
        ultima = db.session.query(db.func.max(cls.consulted_at)).scalar()
        return (ultima - timedelta(hours=3)).date() if ultima else None

    @property
    def valor(self):
        return self.confirmed_valor if self.confirmed_valor is not None else self.extracted_valor

    @property
    def vencimento(self):
        return self.confirmed_vencimento if self.confirmed_vencimento is not None else self.extracted_vencimento

    def status_display(self, today=None):
        """'vencida' se ainda não resolvida e o vencimento já passou; senão, o status bruto."""
        if self.status in ("pending_review", "confirmed"):
            today = today or date.today()
            if self.vencimento and self.vencimento < today:
                return "vencida"
        return self.status

    def __repr__(self):
        return f"<Fine {self.numero_ait} car={self.car_id} {self.status}>"


class RecurringItem(db.Model):
    """Custo ou receita fixa por carro (ex: prestação de financiamento, seguro, rastreador)."""

    __tablename__ = "recurring_items"

    id = db.Column(db.Integer, primary_key=True)
    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    paid_by = db.Column(db.String(20))
    type = db.Column(db.String(10), nullable=False)  # "income" | "expense"
    frequency = db.Column(db.String(10), nullable=False)  # "weekly" | "monthly"
    weekday = db.Column(db.Integer)
    day_of_month = db.Column(db.Integer)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date)
    active = db.Column(db.Boolean, default=True, nullable=False)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    car = db.relationship("Car", backref="recurring_items")
    occurrences = db.relationship(
        "RecurringOccurrence", back_populates="item", order_by="RecurringOccurrence.due_date"
    )

    def parcelas_restantes(self, today=None):
        """Quantas parcelas ainda faltam vencer (None se não houver data de término definida)."""
        if not self.end_date:
            return None
        today = today or date.today()
        if today > self.end_date:
            return 0
        from recorrencia import gerar_datas_vencimento

        inicio = max(self.start_date, today)
        return sum(
            1
            for _ in gerar_datas_vencimento(
                inicio, self.frequency, self.weekday, self.day_of_month, self.end_date
            )
        )

    def __repr__(self):
        return f"<RecurringItem {self.name} car={self.car_id} {self.type}>"


class RecurringOccurrence(db.Model):
    """Ocorrência mensal/semanal de um RecurringItem, marcada paga/recebida manualmente."""

    __tablename__ = "recurring_occurrences"
    __table_args__ = (
        db.UniqueConstraint("recurring_item_id", "due_date", name="uq_item_due_date"),
    )

    id = db.Column(db.Integer, primary_key=True)
    recurring_item_id = db.Column(db.Integer, db.ForeignKey("recurring_items.id"), nullable=False)
    due_date = db.Column(db.Date, nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    status = db.Column(db.String(10), nullable=False, default="pending")  # "pending" | "paid"
    paid_date = db.Column(db.Date)
    # Quem pagou esta parcela; vazio = segue o "Pago por" da conta fixa.
    paid_by = db.Column(db.String(20))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    item = db.relationship("RecurringItem", back_populates="occurrences")

    @property
    def pago_por(self):
        return self.paid_by or self.item.paid_by

    def __repr__(self):
        return f"<RecurringOccurrence item={self.recurring_item_id} due={self.due_date} {self.status}>"


class AdHocEntry(db.Model):
    """Lançamento avulso (não-fixo) por carro: conserto, pneu, guincho, multa, etc.

    Não entra na projeção de fluxo de caixa — só no realizado do mês.
    """

    __tablename__ = "ad_hoc_entries"

    id = db.Column(db.Integer, primary_key=True)
    car_id = db.Column(db.Integer, db.ForeignKey("cars.id"), nullable=False)
    type = db.Column(db.String(10), nullable=False)  # "income" | "expense"
    description = db.Column(db.String(255), nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    entry_date = db.Column(db.Date, nullable=False)
    created_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    car = db.relationship("Car", backref="ad_hoc_entries")
    created_by = db.relationship("User")

    def __repr__(self):
        return f"<AdHocEntry {self.description} {self.amount} {self.type}>"


SOCIOS = ("Ximas", "Henrique")


class PartnerContribution(db.Model):
    """Aporte mensal feito por um sócio no caixa da empresa (não vinculado a carro)."""

    __tablename__ = "partner_contributions"

    id = db.Column(db.Integer, primary_key=True)
    partner = db.Column(db.String(20), nullable=False)  # "Ximas" | "Henrique"
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    day_of_month = db.Column(db.Integer, nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date)
    active = db.Column(db.Boolean, default=True, nullable=False)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    occurrences = db.relationship(
        "PartnerContributionOccurrence",
        back_populates="contribution",
        order_by="PartnerContributionOccurrence.due_date",
    )

    def __repr__(self):
        return f"<PartnerContribution {self.partner} {self.amount}>"


class PartnerContributionOccurrence(db.Model):
    """Aporte de sócio efetivo num mês.

    Vem de um aporte mensal programado (contribution_id) ou é criado automaticamente
    quando uma conta fixa paga por um sócio é marcada como paga (recurring_occurrence_id).
    """

    __tablename__ = "partner_contribution_occurrences"
    __table_args__ = (
        db.UniqueConstraint("contribution_id", "due_date", name="uq_contribution_due_date"),
    )

    id = db.Column(db.Integer, primary_key=True)
    contribution_id = db.Column(
        db.Integer, db.ForeignKey("partner_contributions.id"), nullable=True
    )
    recurring_occurrence_id = db.Column(
        db.Integer, db.ForeignKey("recurring_occurrences.id"), unique=True, nullable=True
    )
    partner = db.Column(db.String(20), nullable=False)
    due_date = db.Column(db.Date, nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    status = db.Column(db.String(10), nullable=False, default="pending")  # "pending" | "received"
    received_date = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    contribution = db.relationship("PartnerContribution", back_populates="occurrences")
    recurring_occurrence = db.relationship("RecurringOccurrence", backref=db.backref("aporte", uselist=False))

    @property
    def origem(self):
        if self.recurring_occurrence:
            item = self.recurring_occurrence.item
            return f"Pagou {item.name} ({item.car.plate})"
        return "Aporte mensal"

    def __repr__(self):
        return f"<PartnerContributionOccurrence {self.contribution_id} {self.due_date} {self.status}>"


class CashSettings(db.Model):
    """Configuração única (id=1) do saldo inicial de caixa, ponto de partida da projeção."""

    __tablename__ = "cash_settings"

    id = db.Column(db.Integer, primary_key=True)
    saldo_inicial = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    saldo_data = db.Column(db.Date, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    @classmethod
    def get(cls):
        settings = cls.query.get(1)
        if settings is None:
            settings = cls(id=1, saldo_inicial=0, saldo_data=date.today())
            db.session.add(settings)
            db.session.commit()
        return settings
