const INSPECTION_GRID_TITLE = "Checklist da vistoria";
const INSPECTION_ROWS = [
  ["tires_without_damage", "Pneus sem cortes ou bolhas"],
  ["tire_pressure_checked", "Calibragem verificada"],
  ["spare_tire_ok", "Estepe em boas condições"],
  ["oil_level_ok", "Nível do óleo adequado"],
  ["cooling_ok", "Arrefecimento adequado (motor frio)"],
  ["no_apparent_leaks", "Sem vazamentos aparentes"],
  ["no_dashboard_warnings", "Sem alertas no painel"],
  ["brakes_ok", "Freios funcionando"],
  ["steering_suspension_ok", "Direção e suspensão sem ruídos"],
  ["lights_signals_brake_ok", "Faróis, setas e freio funcionando"],
  ["wipers_ok", "Limpadores funcionando"],
  ["seatbelts_ok", "Cintos funcionando"],
  ["air_conditioning_ok", "Ar-condicionado funcionando"],
  ["interior_clean", "Interior limpo e sem odores"],
  ["body_glass_ok", "Lataria e vidros sem novas avarias"],
  ["seats_doors_windows_ok", "Bancos, portas e vidros funcionando"]
];
const INSPECTION_PHOTOS = [
  ["front", "Foto — frente"],
  ["rear", "Foto — traseira"],
  ["sides", "Foto — laterais"],
  ["dashboard", "Foto — painel"],
  ["interior", "Foto — interior"],
  ["oil_sticker", "Foto — adesivo do óleo"]
];

function onWeeklyInspectionSubmit(e) {
  if (!e || !e.namedValues || !e.range) {
    throw new Error("Configure um gatilho de envio de formulário da planilha.");
  }

  const values = e.namedValues;
  const sheet = e.range.getSheet();
  const checklist = {};
  INSPECTION_ROWS.forEach(([key, label]) => {
    checklist[key] = weeklyAnswer_(values, `${INSPECTION_GRID_TITLE} [${label}]`);
  });

  const safetyAnswer = weeklyAnswer_(values, "Problema que impede uso seguro?");
  if (safetyAnswer !== "Sim" && safetyAnswer !== "Não") {
    throw new Error("A resposta sobre impedimento de segurança está ausente ou inválida.");
  }
  const declaration = "Declaro que as informações correspondem às condições observadas";
  const payload = {
    response_id: `${sheet.getParent().getId()}:${sheet.getSheetId()}:${e.range.getRow()}`,
    driver_name: weeklyAnswer_(values, "Nome do motorista"),
    plate: weeklyAnswer_(values, "Placa"),
    inspection_date: weeklyDateIso_(weeklyAnswer_(values, "Data")),
    odometer_km: weeklyNumber_(weeklyAnswer_(values, "Quilometragem atual")),
    next_oil_change_km: weeklyNumber_(weeklyAnswer_(values, "KM da próxima troca de óleo")),
    checklist: checklist,
    safety_issue: safetyAnswer === "Sim",
    issue_description: weeklyAnswer_(values, "Descrição dos problemas"),
    declaration_confirmed: weeklyAnswer_(values, "Declaração de veracidade") === declaration
  };

  INSPECTION_PHOTOS.forEach(([key, title]) => {
    payload[`photo_${key}_base64`] = weeklyImageBase64_(weeklyAnswer_(values, title));
  });

  const properties = PropertiesService.getScriptProperties();
  const url = properties.getProperty("MAINTENANCE_WEBHOOK_URL");
  const token = properties.getProperty("MAINTENANCE_FORMS_TOKEN");
  if (!url || !token) {
    throw new Error("Configure MAINTENANCE_WEBHOOK_URL e MAINTENANCE_FORMS_TOKEN nas propriedades do script.");
  }

  const response = UrlFetchApp.fetch(`${url.replace(/\/$/, "")}/vistoria-semanal`, {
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

function weeklyAnswer_(namedValues, title) {
  const value = namedValues[title];
  return value && value.length ? String(value[0]).trim() : "";
}

function weeklyDateIso_(value) {
  if (!value) return "";
  const text = String(value).trim();
  let match = text.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/);
  if (match) return `${match[1]}-${match[2].padStart(2, "0")}-${match[3].padStart(2, "0")}`;
  match = text.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
  if (!match) throw new Error(`Data inválida: ${text}`);
  return `${match[3]}-${match[2].padStart(2, "0")}-${match[1].padStart(2, "0")}`;
}

function weeklyNumber_(value) {
  if (!value) return "";
  let text = String(value).trim().replace(/\s/g, "");
  if (text.includes(",")) text = text.replace(/\./g, "").replace(",", ".");
  const number = Number(text);
  if (!Number.isFinite(number)) throw new Error(`Número inválido: ${value}`);
  return number;
}

function weeklyImageBase64_(answer) {
  if (!answer) throw new Error("Uma das fotos obrigatórias não foi enviada.");
  const url = String(answer).split(",")[0].trim();
  const match = url.match(/[-\w]{25,}/);
  if (!match) throw new Error(`Não consegui identificar o arquivo enviado: ${url}`);
  const blob = DriveApp.getFileById(match[0]).getBlob();
  const type = blob.getContentType();
  if (!["image/jpeg", "image/png", "image/webp"].includes(type)) {
    throw new Error(`${blob.getName()} precisa ser uma foto JPEG, PNG ou WebP.`);
  }
  const bytes = blob.getBytes();
  if (bytes.length > 1_500_000) {
    throw new Error(`${blob.getName()} excede o limite de 1,5 MB.`);
  }
  return Utilities.base64Encode(bytes);
}
