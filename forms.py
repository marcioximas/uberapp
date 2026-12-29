from datetime import date

from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileAllowed, FileRequired
from wtforms import (
    StringField,
    PasswordField,
    IntegerField,
    FloatField,
    DecimalField,
    DateField,
    SelectField,
    TextAreaField,
    SubmitField,
)
from wtforms.validators import DataRequired, Optional, Length, NumberRange, ValidationError

from models import DepositEntry


class LoginForm(FlaskForm):
    username = StringField("Usuário", validators=[DataRequired()])
    password = PasswordField("Senha", validators=[DataRequired()])
    submit = SubmitField("Entrar")


class CarForm(FlaskForm):
    plate = StringField("Placa", validators=[DataRequired(), Length(max=20)])
    model = StringField("Modelo", validators=[Optional(), Length(max=120)])
    year = IntegerField("Ano", validators=[Optional()])
    renavam = StringField("RENAVAM", validators=[Optional(), Length(max=20)])
    chassi = StringField("Chassi", validators=[Optional(), Length(max=30)])
    current_km = FloatField("KM atual", validators=[Optional(), NumberRange(min=0)])
    submit = SubmitField("Salvar")


class DriverForm(FlaskForm):
    name = StringField("Nome", validators=[DataRequired(), Length(max=120)])
    phone = StringField("Telefone", validators=[Optional(), Length(max=30)])
    document = StringField("CPF", validators=[Optional(), Length(max=20)])
    payer_names = StringField("Pagadores alternativos", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Salvar")


class RentalAgreementForm(FlaskForm):
    driver_id = SelectField("Motorista", coerce=int, validators=[DataRequired()])
    amount = DecimalField("Valor do aluguel (R$)", places=2, validators=[DataRequired()])
    discounted_amount = DecimalField(
        "Valor com desconto (se pagar em dia/adiantado)",
        places=2,
        validators=[Optional()],
    )
    frequency = SelectField(
        "Frequência",
        choices=[("weekly", "Semanal"), ("monthly", "Mensal")],
        validators=[DataRequired()],
    )
    weekday = SelectField(
        "Dia da semana (aluguel semanal)",
        choices=[
            ("0", "Segunda"),
            ("1", "Terça"),
            ("2", "Quarta"),
            ("3", "Quinta"),
            ("4", "Sexta"),
            ("5", "Sábado"),
            ("6", "Domingo"),
        ],
        validators=[Optional()],
    )
    day_of_month = IntegerField(
        "Dia do mês (aluguel mensal)", validators=[Optional(), NumberRange(min=1, max=28)]
    )
    start_date = DateField("Início da vigência", validators=[DataRequired()])
    valid_until = DateField(
        "Válido até (deixe vazio se for por prazo indeterminado)", validators=[Optional()]
    )
    end_date = DateField(
        "Encerrado em (deixe vazio se o contrato continua)", validators=[Optional()]
    )
    reliability_pct = IntegerField(
        "Confiabilidade de pagamento (%)",
        default=100,
        validators=[Optional(), NumberRange(min=0, max=100)],
    )
    deposit_amount = DecimalField(
        "Caução do contrato (R$)", places=2, validators=[Optional(), NumberRange(min=0)]
    )
    notes = TextAreaField("Observações", validators=[Optional()])
    submit = SubmitField("Salvar contrato")

    def validate_valid_until(self, field):
        if self.start_date.data and field.data < self.start_date.data:
            raise ValidationError("A validade não pode ser antes do início.")

    def validate_end_date(self, field):
        if field.data > date.today():
            raise ValidationError("A data de encerramento não pode ser futura.")
        if self.start_date.data and field.data < self.start_date.data:
            raise ValidationError("A data de encerramento não pode ser antes do início.")


class DepositEntryForm(FlaskForm):
    entry_date = DateField("Data", validators=[DataRequired()])
    kind = SelectField("Tipo", choices=list(DepositEntry.KINDS.items()), validators=[DataRequired()])
    amount = DecimalField("Valor (R$)", places=2, validators=[DataRequired(), NumberRange(min=0.01)])
    reference = StringField("Comprovante ou motivo", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Lançar")


class CSVUploadForm(FlaskForm):
    file = FileField(
        "Extrato ou planilha financeira (.csv ou .xlsx)",
        validators=[FileRequired(), FileAllowed(["csv", "xlsx"], "Envie um arquivo .csv ou .xlsx")],
    )
    submit = SubmitField("Importar")


class ManualAssignForm(FlaskForm):
    # CSRF é desabilitado aqui e renderizado manualmente (sem prefixo) no template,
    # já que várias instâncias deste form (uma por transação) aparecem na mesma
    # página com prefix= — um campo csrf_token prefixado não bate com o nome
    # ("csrf_token") que a proteção CSRF global do Flask-WTF espera encontrar.
    class Meta:
        csrf = False

    expected_charge_id = SelectField("Cobrança esperada", coerce=int, validators=[DataRequired()])
    submit = SubmitField("Vincular")


class GPSUploadForm(FlaskForm):
    car_id = SelectField("Carro", coerce=int, validators=[DataRequired()])
    image = FileField(
        "Print do GPS",
        validators=[FileRequired(), FileAllowed(["jpg", "jpeg", "png"], "Envie uma imagem")],
    )
    submit = SubmitField("Enviar")


class GPSTextReportForm(FlaskForm):
    texto = TextAreaField(
        "Relatório \"Informações gerais\" colado do rastreador",
        validators=[DataRequired()],
    )
    submit = SubmitField("Analisar relatório")


class GPSReviewForm(FlaskForm):
    reading_date = DateField("Data do resumo", validators=[Optional()])
    confirmed_km = IntegerField("KM rodado", validators=[DataRequired(), NumberRange(min=0)])
    confirmed_max_speed = IntegerField("Velocidade máxima (km/h)", validators=[Optional()])
    confirmed_moving_time_minutes = IntegerField(
        "Tempo em movimento (minutos)", validators=[Optional()]
    )
    submit = SubmitField("Confirmar")


class MaintenanceItemForm(FlaskForm):
    name = StringField("Item de manutenção", validators=[DataRequired(), Length(max=120)])
    km_interval = IntegerField("Intervalo (KM)", validators=[Optional(), NumberRange(min=1)])
    date_interval_days = IntegerField(
        "Intervalo (dias)", validators=[Optional(), NumberRange(min=1)]
    )
    notes = TextAreaField("Observações", validators=[Optional()])
    submit = SubmitField("Salvar")


class MaintenanceLogForm(FlaskForm):
    done_date = DateField("Data do serviço", validators=[DataRequired()])
    done_km = IntegerField("KM na data do serviço", validators=[DataRequired(), NumberRange(min=0)])
    cost = DecimalField("Custo (R$)", places=2, validators=[Optional()])
    notes = TextAreaField("Observações", validators=[Optional()])
    submit = SubmitField("Registrar serviço")


_PDF = [FileAllowed(["pdf"], "Envie apenas arquivos PDF.")]


class VehicleServiceForm(FlaskForm):
    description = StringField("O que foi trocado/feito", validators=[DataRequired(), Length(max=255)])
    service_date = DateField("Data", validators=[DataRequired()])
    service_km = IntegerField("KM", validators=[Optional(), NumberRange(min=0)])
    cost = DecimalField("Valor (R$)", places=2, validators=[Optional()])
    invoice = FileField("PDF da nota fiscal", validators=[Optional()] + _PDF)
    payment = FileField("PDF do comprovante de pagamento", validators=[Optional()] + _PDF)
    next_change_date = DateField("Previsão próxima troca (data)", validators=[Optional()])
    next_change_km = IntegerField("Previsão próxima troca (KM)", validators=[Optional(), NumberRange(min=0)])
    notes = TextAreaField("Observações", validators=[Optional()])
    submit = SubmitField("Salvar troca")


class VehicleComponentsForm(FlaskForm):
    battery_description = StringField("Bateria atual (marca/modelo)", validators=[Optional(), Length(max=120)])
    battery_installed_date = DateField("Bateria instalada em", validators=[Optional()])
    battery_next_change_date = DateField("Previsão troca da bateria", validators=[Optional()])
    tires_description = StringField("Pneus atuais (marca/medida)", validators=[Optional(), Length(max=120)])
    tires_installed_date = DateField("Pneus instalados em", validators=[Optional()])
    tires_installed_km = IntegerField("KM na instalação dos pneus", validators=[Optional(), NumberRange(min=0)])
    tires_next_change_date = DateField("Previsão troca dos pneus (data)", validators=[Optional()])
    tires_next_change_km = IntegerField("Previsão troca dos pneus (KM)", validators=[Optional(), NumberRange(min=0)])
    submit = SubmitField("Salvar bateria e pneus")


class RecurringItemForm(FlaskForm):
    name = StringField("Nome (ex: Prestação financiamento)", validators=[DataRequired(), Length(max=120)])
    amount = DecimalField("Valor (R$)", places=2, validators=[DataRequired()])
    paid_by = SelectField(
        "Pago por",
        choices=[
            ("", "Selecione"),
            ("A pagar", "A pagar"),
            ("Carros", "Carros"),
            ("Ximas", "Ximas"),
            ("Henrique", "Henrique"),
        ],
        validators=[DataRequired()],
    )
    type = SelectField(
        "Tipo", choices=[("expense", "Saída"), ("income", "Entrada")], validators=[DataRequired()]
    )
    frequency = SelectField(
        "Frequência",
        choices=[("weekly", "Semanal"), ("monthly", "Mensal")],
        validators=[DataRequired()],
    )
    weekday = SelectField(
        "Dia da semana (se semanal)",
        choices=[
            ("0", "Segunda"),
            ("1", "Terça"),
            ("2", "Quarta"),
            ("3", "Quinta"),
            ("4", "Sexta"),
            ("5", "Sábado"),
            ("6", "Domingo"),
        ],
        validators=[Optional()],
    )
    day_of_month = IntegerField(
        "Dia do mês (se mensal)", validators=[Optional(), NumberRange(min=1, max=28)]
    )
    start_date = DateField("Início da vigência", validators=[DataRequired()])
    installments = IntegerField(
        "Número de parcelas (deixe em branco se não tiver fim definido)",
        validators=[Optional(), NumberRange(min=1, max=600)],
    )
    notes = TextAreaField("Observações", validators=[Optional()])
    submit = SubmitField("Salvar")


from models import SOCIOS as _SOCIOS

SOCIOS = [(nome, nome) for nome in _SOCIOS]


class PartnerContributionForm(FlaskForm):
    partner = SelectField("Sócio", choices=[("", "Selecione")] + SOCIOS, validators=[DataRequired()])
    amount = DecimalField("Valor mensal (R$)", places=2, validators=[DataRequired()])
    day_of_month = IntegerField(
        "Dia do mês", validators=[DataRequired(), NumberRange(min=1, max=28)]
    )
    start_date = DateField("Início", validators=[DataRequired()])
    installments = IntegerField(
        "Número de meses (deixe em branco se não tiver fim definido)",
        validators=[Optional(), NumberRange(min=1, max=600)],
    )
    notes = TextAreaField("Observações", validators=[Optional()])
    submit = SubmitField("Salvar")


class AdHocEntryForm(FlaskForm):
    car_id = SelectField("Carro", coerce=int, validators=[DataRequired()])
    type = SelectField(
        "Tipo", choices=[("expense", "Saída"), ("income", "Entrada")], validators=[DataRequired()]
    )
    description = StringField("Descrição", validators=[DataRequired(), Length(max=255)])
    amount = DecimalField("Valor (R$)", places=2, validators=[DataRequired()])
    entry_date = DateField("Data (1ª parcela)", validators=[DataRequired()])
    installments = IntegerField(
        "Número de parcelas",
        default=1,
        validators=[Optional(), NumberRange(min=1, max=600)],
    )
    submit = SubmitField("Lançar")


class FineReviewForm(FlaskForm):
    confirmed_valor = DecimalField("Valor (R$)", places=2, validators=[DataRequired()])
    confirmed_vencimento = DateField("Vencimento", validators=[Optional()])
    driver_id = SelectField("Motorista responsável", coerce=int, default=0)
    notes = TextAreaField("Observações", validators=[Optional()])
    submit = SubmitField("Confirmar")


class CashSettingsForm(FlaskForm):
    saldo_inicial = DecimalField("Saldo inicial (R$)", places=2, validators=[DataRequired()])
    saldo_data = DateField("Data de referência do saldo", validators=[DataRequired()])
    submit = SubmitField("Salvar")
