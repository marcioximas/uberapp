function onFormSubmit(e) {
  if (!e || !e.namedValues || !e.range) {
    throw new Error("Configure um gatilho de envio de formulário da planilha.");
  }

  const values = e.namedValues;
  const sheet = e.range.getSheet();
  const responseId = `${sheet.getParent().getId()}:${sheet.getSheetId()}:${e.range.getRow()}`;
  const payload = {
    response_id: responseId,
    plate: answer_(values, "Placa do veículo"),
    driver_name: answer_(values, "Nome do motorista"),
    description: answer_(values, "O que foi trocado/feito"),
    service_date: dateIso_(answer_(values, "Data da troca")),
    service_km: number_(answer_(values, "KM na data")),
    cost: number_(answer_(values, "Valor (R$)")),
    next_change_date: dateIso_(answer_(values, "Previsão próxima troca (data)")),
    next_change_km: number_(answer_(values, "Previsão próxima troca (KM)")),
    notes: answer_(values, "Observações"),
    invoice_base64: pdfBase64_(answer_(values, "PDF da nota fiscal")),
    payment_base64: pdfBase64_(answer_(values, "PDF do comprovante de pagamento")),
    battery_description: answer_(values, "Bateria atual (marca/modelo)"),
    battery_installed_date: dateIso_(answer_(values, "Bateria instalada em")),
    battery_next_change_date: dateIso_(answer_(values, "Previsão troca da bateria")),
    tires_description: answer_(values, "Pneus atuais (marca/medida)"),
    tires_installed_date: dateIso_(answer_(values, "Pneus instalados em")),
    tires_installed_km: number_(answer_(values, "KM na instalação dos pneus")),
    tires_next_change_date: dateIso_(answer_(values, "Previsão troca dos pneus (data)")),
    tires_next_change_km: number_(answer_(values, "Previsão troca dos pneus (KM)"))
  };

  const properties = PropertiesService.getScriptProperties();
  const url = properties.getProperty("MAINTENANCE_WEBHOOK_URL");
  const token = properties.getProperty("MAINTENANCE_FORMS_TOKEN");
  if (!url || !token) {
    throw new Error("Configure MAINTENANCE_WEBHOOK_URL e MAINTENANCE_FORMS_TOKEN nas propriedades do script.");
  }

  const response = UrlFetchApp.fetch(url, {
    method: "post",
    contentType: "application/json",
    headers: { Authorization: `Bearer ${token}` },
    payload: JSON.stringify(payload),
    muteHttpExceptions: true
  });
  const status = response.getResponseCode();
  if (status < 200 || status >= 300) {
    throw new Error(`App respondeu HTTP ${status}: ${response.getContentText()}`);
  }
}

function answer_(namedValues, title) {
  const value = namedValues[title];
  return value && value.length ? String(value[0]).trim() : "";
}

function dateIso_(value) {
  if (!value) return "";
  const text = String(value).trim();
  let match = text.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/);
  if (match) return `${match[1]}-${match[2].padStart(2, "0")}-${match[3].padStart(2, "0")}`;
  match = text.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
  if (!match) throw new Error(`Data inválida: ${text}`);
  return `${match[3]}-${match[2].padStart(2, "0")}-${match[1].padStart(2, "0")}`;
}

function number_(value) {
  if (!value) return "";
  let text = String(value).trim().replace(/\s/g, "");
  if (text.includes(",")) text = text.replace(/\./g, "").replace(",", ".");
  const number = Number(text);
  if (!Number.isFinite(number)) throw new Error(`Número inválido: ${value}`);
  return number;
}

function pdfBase64_(answer) {
  if (!answer) return "";
  const url = String(answer).split(",")[0].trim();
  const match = url.match(/[-\w]{25,}/);
  if (!match) throw new Error(`Não consegui identificar o arquivo enviado: ${url}`);
  const blob = DriveApp.getFileById(match[0]).getBlob();
  if (blob.getContentType() !== "application/pdf" && !/\.pdf$/i.test(blob.getName())) {
    throw new Error(`${blob.getName()} não é um PDF.`);
  }
  if (blob.getBytes().length > 5 * 1024 * 1024) {
    throw new Error(`${blob.getName()} excede o limite de 5 MB.`);
  }
  return Utilities.base64Encode(blob.getBytes());
}
