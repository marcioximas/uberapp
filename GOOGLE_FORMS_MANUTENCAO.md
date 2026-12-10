# Integração de manutenção com Google Forms

As respostas do formulário chegam como pendentes. Um usuário autenticado revisa a placa, serviço, previsões e PDFs na tela **Manutenção → Respostas do formulário**. Só ao aprovar a resposta ela entra no histórico do veículo. O identificador da linha da planilha evita registrar uma mesma resposta duas vezes.

## Configurar o app

1. Aplique as migrations no ambiente do app: `flask db upgrade`.
2. Gere um segredo aleatório longo e configure `MAINTENANCE_FORMS_TOKEN` como variável de ambiente no serviço que hospeda o app. Mantenha esse segredo privado.
3. Use a URL pública do app, sem barra final, seguida de `/manutencao/api/google-form`. A integração exige HTTPS.
4. Garanta que `UPLOAD_FOLDER` esteja num disco persistente: os PDFs recebidos são mantidos no app após a aprovação.

O webhook aceita dois PDFs opcionais, cada um com até 5 MB. O limite total do pedido também obedece a `MAX_CONTENT_LENGTH` configurado no app.

## Preparar Google Forms e Sheets

Crie uma pergunta com cada título abaixo. O Apps Script usa os títulos exatamente como escritos:

- `Placa do veículo` — lista suspensa, com placas cadastradas no app.
- `Nome do motorista` — resposta curta.
- `O que foi trocado/feito` — resposta curta obrigatória.
- `Data da troca` — data obrigatória.
- `KM na data` — resposta curta numérica.
- `Valor (R$)` — resposta curta numérica.
- `PDF da nota fiscal` e `PDF do comprovante de pagamento` — upload de arquivo, limitado a PDF; uma resposta por pergunta.
- `Previsão próxima troca (data)` e `Previsão próxima troca (KM)`.
- `Observações`.
- `Bateria atual (marca/modelo)`, `Bateria instalada em` e `Previsão troca da bateria`.
- `Pneus atuais (marca/medida)`, `Pneus instalados em`, `KM na instalação dos pneus`, `Previsão troca dos pneus (data)` e `Previsão troca dos pneus (KM)`.

O upload do Forms requer que o motorista entre numa conta Google. A conta que executa o Apps Script também precisa conseguir ler os arquivos enviados no Drive.
Configure a localidade da planilha como **Brasil**, para que datas e valores digitados sejam interpretados no formato esperado.

## Instalar Apps Script

1. Na planilha de respostas, abra **Extensões → Apps Script** e copie o conteúdo de [`google_forms_manutencao.gs`](./google_forms_manutencao.gs).
2. Em **Configurações do projeto → Propriedades do script**, adicione:
   - `MAINTENANCE_WEBHOOK_URL`: URL do webhook, por exemplo `https://seu-dominio/manutencao/api/google-form`.
   - `MAINTENANCE_FORMS_TOKEN`: o mesmo segredo definido no ambiente do app.
3. Em **Gatilhos**, adicione um gatilho para `onFormSubmit`, origem **Da planilha** e tipo de evento **Ao enviar formulário**.
4. Autorize as permissões solicitadas para acessar o Drive e enviar requisições externas.
5. Faça um envio de teste e confira a execução do script e a fila de revisão no app.

Se o app retornar erro, o detalhe fica no histórico de execuções do Apps Script. Respostas duplicadas são aceitas sem criar outro registro.
