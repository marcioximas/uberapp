# Vistoria Semanal — Frota Uber

O app recebe e mantém o histórico das vistorias e fotos. Cada envio aparece em **Manutenção → Vistorias semanais**; respostas que indiquem risco de segurança ficam destacadas em vermelho. As respostas não alteram automaticamente o estado de locação do veículo: o alerta deve ser avaliado pela equipe.

## Perguntas do Google Forms

Use os títulos exatamente como abaixo, porque o Apps Script localiza as respostas pelos títulos:

1. `Nome do motorista` — resposta curta, obrigatória.
2. `Placa` — resposta curta, obrigatória. Use a placa igual à cadastrada no app.
3. `Data` — data, obrigatória.
4. `Quilometragem atual` — resposta curta com validação de número, obrigatória.
5. `KM da próxima troca de óleo` — resposta curta com validação de número, obrigatória.
6. `Checklist da vistoria` — grade de múltipla escolha; torne a pergunta obrigatória e exija uma resposta por linha:
   - Colunas: `OK`, `Problema`, `Não verificado`.
   - Linhas, exatamente:
     - `Pneus sem cortes ou bolhas`
     - `Calibragem verificada`
     - `Estepe em boas condições`
     - `Nível do óleo adequado`
     - `Arrefecimento adequado (motor frio)`
     - `Sem vazamentos aparentes`
     - `Sem alertas no painel`
     - `Freios funcionando`
     - `Direção e suspensão sem ruídos`
     - `Faróis, setas e freio funcionando`
     - `Limpadores funcionando`
     - `Cintos funcionando`
     - `Ar-condicionado funcionando`
     - `Interior limpo e sem odores`
     - `Lataria e vidros sem novas avarias`
     - `Bancos, portas e vidros funcionando`
7. `Problema que impede uso seguro?` — múltipla escolha `Sim` / `Não`, obrigatória.
8. `Descrição dos problemas` — parágrafo. O app exige descrição quando algum item está marcado como `Problema` ou a resposta de segurança é `Sim`.
9. Seis perguntas de upload, cada uma obrigatória, permitir apenas imagens e limitar a um arquivo:
   - `Foto — frente`
   - `Foto — traseira`
   - `Foto — laterais`
   - `Foto — painel`
   - `Foto — interior`
   - `Foto — adesivo do óleo`
10. `Declaração de veracidade` — caixas de seleção, obrigatória, com a única opção `Declaro que as informações correspondem às condições observadas`.

Os uploads do Google Forms exigem login Google. A conta proprietária do Apps Script precisa ter acesso aos arquivos no Drive. O app aceita JPEG, PNG e WebP com até 1,5 MB por foto; configure no Forms o limite de upload de imagem mais próximo disponível e oriente os motoristas a reduzir fotos maiores antes do envio.

## Instalar o envio automático

1. Aplique as migrations no app com `flask db upgrade`, se ainda não aplicadas.
2. Configure no servidor `MAINTENANCE_FORMS_TOKEN` com um segredo longo. Use HTTPS e mantenha o segredo privado.
3. Na planilha de respostas, abra **Extensões → Apps Script** e copie [`google_forms_vistoria_semanal.gs`](./google_forms_vistoria_semanal.gs).
4. Configure as propriedades do script:
   - `MAINTENANCE_WEBHOOK_URL`: URL do webhook de manutenção sem barra final, por exemplo `https://seu-dominio/manutencao/api/google-form`.
   - `MAINTENANCE_FORMS_TOKEN`: o mesmo segredo definido no servidor.
5. Crie um gatilho de `onWeeklyInspectionSubmit`, origem **Da planilha**, evento **Ao enviar formulário**, e autorize o acesso ao Drive e às requisições externas.
6. Configure a localidade da planilha como **Brasil**, envie um teste e confira a página de vistorias no app e o histórico de execuções do Apps Script.

O identificador da linha da planilha torna o recebimento idempotente. Se uma resposta precisar ser reenviada, o app não duplica o registro. As seis fotos juntas também respeitam o limite de 16 MB por requisição do app.
