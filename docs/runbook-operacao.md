# Runbook de operação contínua — Presença Clínica

**Público:** pessoas responsáveis por manter uma instalação.
**Escopo:** rotinas recorrentes (backup, verificação de integridade, monitoramento), atualização
da aplicação e resposta a incidentes. A implantação inicial está descrita em `DEPLOY.md`
(Linux + Docker) e em `docs/implantacao-local.md` (Windows). O procedimento detalhado de
backup e restauração está em `scripts/BACKUP-RESTORE.md`.

Os exemplos de Docker Compose servem à **demonstração local** com dados
fictícios. Para o perfil de produção, aplicar as condições de [implantação](../DEPLOY.md)
e os [controles de operação](processos-cis-v8.md), inclusive credenciais
separadas para preparação, execução, monitoramento e recuperação.

---

## 1. Gestão da `APP_SECRET_KEY` — a seção mais importante deste documento

A `APP_SECRET_KEY` é o segredo central do sistema. Dela dependem, ao mesmo tempo:

| Uso | Onde no código | Consequência de perder/trocar a chave |
|-----|----------------|----------------------------------------|
| Cifra dos campos de PII no banco (envelope AES-256-GCM, prefixo `enc:v2:sw:`) | `app/services/data_protection*.py` | Os dados cifrados ficam **ilegíveis para sempre** |
| Índices cegos de busca (CPF, prontuário, trigramas de nome — HMAC-SHA256) | `app/services/patient_lookup_index.py` | A busca de pacientes **para de encontrar** os registros existentes |
| Cadeia de auditoria (hash encadeado + impressão digital do segredo) | `app/services/audit_integrity.py`, `audit_service.py` | A trilha não valida e **a aplicação se recusa a subir** |
| Assinatura de sessões e tokens (HMAC) | `app/services/auth_*.py` | Todas as sessões ativas são invalidadas |

### 1.1. Como gerar

O gestor de segredos deve gerar 32 bytes aleatórios e fornecer o resultado
em 64 caracteres hexadecimais. Use uma chave por ambiente. Não exiba o
valor no console, em registros ou em documentação.

### 1.2. Onde guardar

Injete `APP_SECRET_KEY` no processo autorizado ou forneça `APP_SECRET_KEY_FILE`
em arquivo privado montado fora do código. Use só uma das formas. A chave
de desenvolvimento em `data/app_secret.key` também precisa de proteção.
Não inclua chave no Git, na imagem ou nas tarefas de recuperação.

### 1.3. Backup da chave

Guarde a chave da aplicação e a chave de cópia no cofre, com permissões
independentes e histórico de acesso. Para cada conjunto, registre em
inventário restrito quais versões e contextos são necessários à recuperação.
Nenhuma chave deve acompanhar o pacote. A verificação do pacote usa apenas
a chave da cópia. A conferência clínica posterior usa apenas os segredos da
aplicação e, quando aplicável, o contexto DPAPI.

### 1.4. Aviso central: a chave é permanente

**Não existe troca de chave (re-key) suportada pelo sistema.** Isso não é uma recomendação —
é um comportamento verificado no código:

1. Na primeira inicialização, a aplicação grava uma impressão digital do segredo na tabela
   `audit_runtime_state`. Em todo boot seguinte, ela compara o segredo atual com essa
   impressão digital. Se não bater, `initialize_runtime()` lança `AuditIntegrityError` com a
   mensagem *“A trilha de auditoria foi criada com outro segredo. Revise APP_SECRET_KEY antes
   de continuar.”* — e **o servidor não sobe**.
2. Mesmo que o boot fosse forçado, os campos cifrados (`enc:v2:sw:...`) e os índices cegos de
   busca foram derivados da chave antiga: com uma chave nova, o PII fica ilegível e a busca de
   pacientes deixa de funcionar.

Consequências práticas:

- **Trocar a chave “por precaução” não é uma opção.** A rotação periódica de segredos, comum
  em outros sistemas, aqui não se aplica — é uma limitação de projeto documentada.
- **Perder a chave equivale a perder o conteúdo dos campos cifrados** de todos os backups já
  feitos. Por isso a cópia de custódia no cofre (seção 1.3) é obrigatória, não opcional.

### 1.5. Se a chave vazar (procedimento honesto — limitação conhecida)

Como não há re-key, um vazamento da `APP_SECRET_KEY` não se resolve “trocando a senha”.
O caminho hoje é **migrar para um ambiente novo com chave nova, a partir de dados decifrados
no ambiente antigo**. Passos:

1. **Trate como incidente de segurança** (seção 6): preserve evidências, registre a linha do
   tempo, acione o encarregado de dados (DPO).
2. **Contenha:** restrinja o acesso de rede à aplicação e ao banco. A chave sozinha não dá
   acesso ao banco, mas quem tiver a chave **e** um dump (ou acesso ao banco) decifra todo o
   PII e pode forjar sessões e eventos de auditoria.
3. **Prepare o ambiente novo:** servidor isolado, banco PostgreSQL vazio,
   chave de aplicação nova (seção 1.1) e certificados novos de banco.
4. **Decifre no ambiente antigo:** o ambiente antigo, com a chave antiga ainda configurada,
   é o único lugar onde os dados decifram. **Não existe ferramenta automatizada de
   exportação/recifragem** — esta é a limitação central. Na prática, a migração exige apoio
   técnico (um script pontual usando `DataProtector.decrypt_text(valor, purpose=...)` no
   ambiente antigo) ou o recadastro manual dos pacientes ativos no ambiente novo.
5. **Recadastre no ambiente novo:** pacientes reinseridos passam a ser cifrados com a chave
   nova; a coleta biométrica precisa ser refeita conforme o fluxo normal de cadastro.
6. **Arquive o ambiente antigo:** preserve uma cópia em mídia isolada e mantenha a chave
   antiga em cofre separado sob acesso de auditoria. Desative o ambiente.
7. **Invalide credenciais colaterais:** senhas do PostgreSQL, senha do administrador da
   aplicação e quaisquer credenciais que circularam junto com a chave.

> **Nota Windows/DPAPI:** no cenário Windows local (`APP_ENCRYPTION_BACKEND=dpapi`), a
> proteção deriva da conta do Windows, não apenas da `APP_SECRET_KEY` — dumps **não são
> restauráveis em outra máquina/conta**. Para produção e backups portáveis,
> use `APP_ENCRYPTION_BACKEND=software` (recomendação do próprio `.env.example`).

---

## 2. Backup agendado

### 2.1. Escopo e frequência

Agendar diariamente `scripts.recovery_set backup` em janela de baixa atividade.
A tarefa pode atrasar gravações clínicas enquanto lê o volume e gera o dump.
Medir o impacto na instalação. Usar o [procedimento de cópia coordenada](../scripts/BACKUP-RESTORE.md)
com banco e recibos, identidade específica, mídia protegida e chave de cópia
independente. Não registrar segredos em argumentos ou logs.

### 2.2. Linux

Adaptar o [serviço](../scripts/systemd/presenca-backup.service) e o
[temporizador](../scripts/systemd/presenca-backup.timer) ao host autorizado.
Provisionar a conta sem login, clientes PostgreSQL, certificados e caminhos.
Restringir `/etc/presenca/backup.env` à administração ou provisioná-lo
a partir do cofre. Validar as permissões de leitura de todos os recibos e
de escrita só no destino. O modelo diário recupera execuções perdidas, admite
até dez minutos de atraso aleatório e limita a execução a uma hora.
Antes de habilitar, testar inclusive falha e atraso. Nenhum agendamento
é instalado pela aplicação.

### 2.3. Windows e monitoramento

No Agendador de Tarefas usar conta dedicada, ambiente virtual, pasta do
projeto e os mesmos argumentos de cópia com caminhos absolutos. Conferir
ACL e custódia do DPAPI quando aplicável. Nos dois sistemas, exigir código
zero, JSON com `sucesso` verdadeiro, `verify` no destino e alerta independente
por erro, falta de execução, espaço baixo ou duração anormal. Ensaiar a
entrega do alerta ao plantão. Preservar a última cópia válida.

### 2.4. Retenção

Manter uma cópia isolada em outro domínio de falha. A organização deve
aprovar prazos, suspensões e descarte de cada geração e suas chaves. Registrar
a eliminação após conferir a recuperação das cópias que permanecerão.

### 2.5. Teste de restore periódico (mensal)

Uma vez por mês, ensaie a recuperação em banco isolado, valide as contagens
e a trilha e comprove a leitura dos recibos a partir da cópia protegida.
Injete `PRESENCA_RESTORE_URL` na tarefa de restauração. A restauração coordenada usa `pg_restore`
em transação única sobre um destino novo. Para os comandos e os critérios
de aceite, siga [backup e restauração](../scripts/BACKUP-RESTORE.md).

## 3. Verificação periódica da cadeia de auditoria

A trilha de auditoria é tamper-evidente: cada evento carrega um hash que encadeia com o
anterior (HMAC-SHA256 com a `APP_SECRET_KEY`). O método `AuditService.verify_chain()`
percorre a cadeia inteira e retorna `True` somente se nenhum registro foi alterado,
removido do meio da cadeia ou reordenado. Limitação conhecida: a remoção **apenas dos
eventos mais recentes** (o fim da cadeia) não é detectável por essa verificação — cada
evento valida o anterior, mas nada ancora o último. Por isso a comparação com o backup
anterior (seção 3.2) também faz parte da análise em caso de suspeita.

**Frequência recomendada:** semanal, e sempre antes de promover um restore ou concluir uma
atualização.

### 3.1. Passo executável

No cenário Docker (Linux), execute dentro do container `app` (que já tem
`PRESENCA_DATABASE_URL` e `APP_SECRET_KEY` no ambiente):

```bash
docker compose exec app python -c "from app.services.audit_service import AuditService; import sys; ok = AuditService().verify_chain(); print('cadeia de auditoria integra' if ok else 'FALHA NA CADEIA DE AUDITORIA'); sys.exit(0 if ok else 1)"
```

No cenário Windows (execução direta no host), rode na raiz do projeto com
`PRESENCA_DATABASE_URL` e `APP_SECRET_KEY` definidas no ambiente:

```powershell
python -c "from app.services.audit_service import AuditService; import sys; ok = AuditService().verify_chain(); print('cadeia de auditoria integra' if ok else 'FALHA NA CADEIA DE AUDITORIA'); sys.exit(0 if ok else 1)"
```

O comando termina com código de saída `0` (íntegra) ou `1` (falha), o que permite acoplá-lo
a um agendador ou sistema de monitoramento.

> `verify_chain()` também retorna `False` quando o segredo configurado não é o mesmo que
> criou a trilha (impressão digital divergente). Nesse caso, porém, a aplicação já teria se
> recusado a subir (seção 1.4) — se o sistema está no ar e a verificação falha, a causa
> provável **não** é configuração.

### 3.2. Se a verificação falhar

Trate como **incidente** (seção 6.2). Em resumo:

1. **Não reinicie nem “conserte” por cima.** Não reinicialize o banco, não apague nem reinsira
   eventos: o estado atual é evidência.
2. **Preserve o estado imediatamente** em mídia isolada fora do ciclo normal, inclusive os logs do período. Mantenha intacta a última cópia de confiança.
3. Compare com o último backup que sabidamente validava: a cadeia quebra **a partir do
   primeiro registro adulterado**, o que ajuda a datar o evento.
4. Acione o DPO e registre a linha do tempo.

---

## 4. Monitoramento

### 4.1. Sondas de saúde

| Endpoint | Tipo | Comportamento |
|----------|------|---------------|
| `GET /health` | Liveness | Sempre `200` com `{"status": "ok"}` se o processo subiu. Usado pelo `HEALTHCHECK` do container. |
| `GET /readyz` | Readiness | Executa `SELECT 1` no PostgreSQL. `200` com `{"status": "ready", ...}` quando o banco responde; `503` com `{"status": "unavailable", ...}` quando não. |

Em produção, usar o conector privado com certificado de monitor autorizado
em `APP_MONITOR_CERT_IDS`. Uma consulta sem essa identidade pode responder
404. Os comandos HTTP locais abaixo valem somente para demonstração.

Regra prática: alarme quando `/readyz` responder `503` (ou não responder) por mais de
1–2 minutos. `/health` respondendo e `/readyz` falhando indica aplicação no ar com banco
indisponível.

```bash
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/readyz
```

### 4.2. Logs e correlação

- Com `APP_ENV=production`, os logs saem em **JSON, uma linha por registro**, no `stdout`
  do processo — no Docker, leia com `docker compose logs -f app`.
- Toda resposta HTTP carrega o cabeçalho **`X-Request-Id`**; o mesmo identificador aparece
  no campo `request_id` dos logs daquela requisição. Ao investigar um erro relatado por um
  usuário, peça o horário e busque o `request_id` correspondente.
- **`APP_ENABLE_ACCESS_LOGS=true`** (no `.env`) liga o log estruturado de acesso: um registro
  por requisição com método, rota, status, duração em ms, `request_id`, origem e id numérico
  do usuário — **nunca** corpo, query ou PII. Os loggers vivem no namespace `presenca_clinica`
  (`presenca_clinica.app`, `presenca_clinica.access`).

Sinais que merecem alerta além do `/readyz`:

| Sinal | Onde olhar | Interpretação |
|-------|-----------|---------------|
| Container `app` reiniciando em loop | `docker compose ps`, `docker compose logs app` | Erro de configuração (ex.: segredo divergente — seção 1.4) ou banco fora |
| Backup diário sem linha `OK` | Log da rotina (seção 2.2/2.3) | Falha de backup — corrigir no mesmo dia |
| Disco do host acima de ~80 % | `df -h` (volumes do Postgres e `backups/`) | Risco para o banco e para a rotina de backup |
| Rajada de `429`/falhas de login no access log | `docker compose logs app` | Possível abuso; os limites de taxa são em memória e zeram a cada restart |

---

## 5. Atualização da aplicação

### 5.1. Janela recomendada

Planeje uma janela de manutenção sem gravações concorrentes. Confirme a
disponibilidade de uma cópia íntegra recente e de um ponto de retorno.
Mantenha a versão anterior identificada e aprovada.

### 5.2. Procedimento

1. Gere e valide o conjunto da seção 2 com a identidade de cópia.
2. Confira origem e alterações da versão, inventário, dependências e resultado
   de `scripts.review_findings`. Registre a aprovação antes de distribuir.
3. Execute `python -m scripts.prepare_database` com a conta de preparação em
   manutenção. Na demonstração, o Compose executa o serviço `prepare`.
4. Inicie o serviço web apenas com a conta de execução e os materiais
   necessários a esse papel. Confirme o inventário e a política de acesso.

### 5.3. Verificação pós-atualização

Confirme as sondas da seção 4.1 com a identidade de monitoramento e a cadeia
da seção 3.1. Teste login com MFA, visão da unidade e leitura autorizada.
Registre a versão efetivamente aplicada e o resultado antes de liberar.

### 5.4. Rollback

1. Isole a versão com falha. Confira a compatibilidade do esquema, dos dados e
   dos contextos de proteção antes de retornar à versão aprovada.
2. Se houver incompatibilidade, use uma base nova, outro volume e o plano da
   seção 2.5. Meça a perda de alterações desde a cópia e obtenha aprovação
   para a retomada. Preserve o estado anterior e suas evidências.
3. Registre versão de origem, versão de destino, motivo e reteste.

Lembre-se: **uma única instância de `app`** (o rate limit em memória não é compartilhado
entre réplicas — limitação documentada em `DEPLOY.md`).

---

## 6. Resposta a incidente

Princípios que valem para **todos** os cenários:

- **Preservar evidência antes de corrigir:** dump do banco em mídia isolada, cópia dos logs
  (`docker compose logs app db > incidente-AAAAMMDD.log`), nada de reinicializar banco ou
  apagar registros “para limpar”.
- **Acionar os responsáveis pela proteção de dados.** Informe o que aconteceu,
  a extensão conhecida e as medidas adotadas. Encaminhe a avaliação das
  obrigações e dos prazos à equipe responsável pela instalação.
- **Registrar a linha do tempo:** desde o primeiro sinal, anote data/hora, o que foi
  observado, o que foi feito e por quem. Esse registro sustenta a comunicação legal e a
  análise posterior.

### 6.1. Suspeita de vazamento de dados

1. Contenha: restrinja o acesso de rede à aplicação e ao banco (firewall/proxy); se houver
   conta de usuário suspeita, um administrador a desativa pela tela de usuários.
2. Preserve evidência (dump + logs) e registre a linha do tempo.
3. Use a trilha de auditoria (tela `/audit`, perfil de auditoria) para delimitar o escopo:
   quem acessou o quê, quando, a partir de qual origem.
4. Se houver qualquer possibilidade de a `APP_SECRET_KEY` ter sido exposta, siga **também**
   a seção 1.5 (migração para ambiente novo com chave nova).
5. Acione o DPO (art. 48 LGPD) e troque credenciais potencialmente expostas (senhas de
   banco, senhas de usuários administrativos).

### 6.2. Falha na verificação da cadeia de auditoria (`verify_chain()` retornou falha)

1. Presuma adulteração até prova em contrário — a cadeia só quebra se um evento foi
   alterado, removido ou reordenado.
2. **Não reinicie a aplicação por cima e não “regrave” a trilha.** Preserve dump e logs
   imediatamente (seção 3.2).
3. Date o evento comparando com o último backup em que a verificação passava.
4. Investigue acesso direto ao banco no período (quem tem credenciais do PostgreSQL, sessões
   administrativas, acessos ao host).
5. Acione o DPO e registre a linha do tempo. A decisão de retomar operação sobre a base
   atual ou sobre um restore validado é conjunta (TI + DPO + gestão).

### 6.3. Perda da `APP_SECRET_KEY`

1. Primeiro, esgote a recuperação: cofre institucional (seção 1.3), `.env` do servidor,
   volume `presenca_data` (arquivo `data/app_secret.key`, se o fallback local foi usado).
2. Se a chave está de fato perdida: **os campos cifrados de todos os bancos e backups são
   irrecuperáveis** (AES-256-GCM sem a chave não decifra) e a aplicação não subirá com uma
   chave nova sobre o banco antigo (seção 1.4).
3. O caminho de retomada é um ambiente novo: banco vazio, chave nova, recadastro dos
   pacientes ativos (incluindo nova coleta biométrica) — na prática, o mesmo desfecho da
   seção 1.5, porém **sem** a etapa de decifrar dados antigos, que deixa de ser possível.
4. Arquive o banco antigo como está (histórico não cifrado, como datas de atendimento,
   permanece legível para fins de auditoria).
5. Acione o DPO: indisponibilidade definitiva de dados pessoais também é incidente relevante.
6. Registre a lição no pós-incidente: quase sempre a causa raiz é custódia de chave
   inadequada — revise a seção 1.3.

### 6.4. Corrupção do banco de dados

1. Pare a aplicação (`docker compose stop app`) para cessar escrita sobre dados corrompidos.
2. Preserve o estado: tente um dump do banco corrompido e/ou um snapshot do volume
   `presenca_pgdata`; guarde os logs do PostgreSQL (`docker compose logs db`).
3. Restaure o backup validado mais recente **em banco novo** (seção 2.5 — o script exige
   destino novo justamente para nunca sobrescrever a produção).
4. Valide o restore: contagens, verificação da cadeia de auditoria (seção 3.1) e login de
   teste, com a aplicação apontada para o banco restaurado.
5. Só então aponte a produção para o banco novo e suba a aplicação.
6. Avalie a janela de perda (RPO): medir o intervalo desde a última cópia íntegra recuperada. Comunique a recepção sobre registros a relançar e informe
   o DPO se houver perda de dados pessoais.
7. Investigue a causa (disco, queda de energia, falha do host) antes de considerar o
   incidente encerrado.

---

## 7. Tabela consolidada de rotinas

| Frequência | Rotina | Referência |
|------------|--------|------------|
| Diária (após configurar) | Gerar e conferir conjunto de banco e recibos | Seção 2.2 / 2.3 |
| Diária (manual, minutos) | Conferir o resultado da cópia e o espaço em disco | Seções 2.2 e 4.2 |
| Semanal | Verificar a cadeia de auditoria (`verify_chain`) | Seção 3.1 |
| Semanal | Conferir `/readyz`, `docker compose ps` e logs de erro do período | Seção 4 |
| Mensal | Restaurar em banco novo, validar e descartar o ensaio sob autorização | Seção 2.5 |
| Mensal | Conferir retenção aprovada e descarte documentado | Seção 2.4 |
| Mensal | Conferir a custódia da chave no cofre (existe, acessível, acesso registrado) | Seção 1.3 |
| A cada atualização | Backup prévio, atualização, verificação pós-deploy (health, readyz, cadeia, login) | Seção 5 |
| Semestral (sugestão) | Ensaio completo de recuperação: restore + chave vinda do cofre em ambiente limpo | Seções 1 e 2 |
| Sob demanda | Resposta a incidente: preservar evidência, acionar DPO, linha do tempo | Seção 6 |
