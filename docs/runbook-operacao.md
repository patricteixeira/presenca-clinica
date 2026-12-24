# Runbook de operação contínua — Presença Clínica

**Público:** pessoas responsáveis por manter uma instalação.
**Escopo:** rotinas recorrentes (backup, verificação de integridade, monitoramento), atualização
da aplicação e resposta a incidentes. A implantação inicial está descrita em `DEPLOY.md`
(Linux + Docker) e em `docs/implantacao-local.md` (Windows). O procedimento detalhado de
backup e restauração está em `scripts/BACKUP-RESTORE.md`.

O cenário de referência deste runbook é o recomendado para produção: **Linux com Docker
Compose** (serviços `app` e `db`), criptografia em repouso com envelope de software
AES-256-GCM (`APP_ENCRYPTION_BACKEND=software`). Onde o procedimento difere no Windows,
há uma nota específica.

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

Gere uma chave de 32 bytes (64 caracteres hexadecimais):

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Cole o valor em `APP_SECRET_KEY=` no arquivo `.env` do servidor. Em produção
(`APP_ENV=production`), a variável é obrigatória: se estiver vazia, a aplicação se recusa
a subir, com o erro *“APP_SECRET_KEY é obrigatória em produção para proteger as
sessões.”* (falha segura).

### 1.2. Onde guardar

- **No servidor:** apenas no `.env` real (que não é versionado), com permissão de leitura
  restrita ao usuário que opera o Docker Compose.
- **Cópia de custódia:** em **cofre de credenciais** (cofre de senhas corporativo
  ou envelope físico lacrado sob dupla custódia). Registre quem tem acesso.
- **Nunca:** no repositório Git, dentro da imagem Docker (o `.dockerignore` já exclui o
  `.env`), em e-mail, em chat ou em documentos compartilhados.

> **Fallback local (`data/app_secret.key`):** fora de produção, se `APP_SECRET_KEY` estiver
> vazia, a aplicação gera um segredo local em `data/app_secret.key`. No Docker Compose esse
> arquivo viveria no volume `presenca_data`. **Em produção, sempre defina `APP_SECRET_KEY`
> explicitamente no `.env`** — e, se por algum motivo o arquivo `data/app_secret.key`
> existir, trate-o com a mesma criticidade da chave.

### 1.3. Backup da chave

A chave deve ser respaldada **no mesmo ciclo dos dumps do banco, porém em cofre separado**:

- O dump do PostgreSQL (seção 2) **não contém** a chave — os scripts de backup avisam isso
  explicitamente na saída.
- Um dump sem a chave correspondente é um backup **inútil para os campos de PII**: os valores
  `enc:v2:sw:...` não decifram.
- Um dump junto com a chave no mesmo lugar anula a cifra: quem obtiver o pacote lê tudo.
- Portanto: dump em um repositório de backup; chave no cofre institucional. Os dois
  atualizados no mesmo ciclo, guardados separados.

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
3. **Prepare o ambiente novo:** servidor/containers novos, banco PostgreSQL vazio, `.env`
   novo com uma `APP_SECRET_KEY` recém-gerada (seção 1.1) e senhas novas de banco.
4. **Decifre no ambiente antigo:** o ambiente antigo, com a chave antiga ainda configurada,
   é o único lugar onde os dados decifram. **Não existe ferramenta automatizada de
   exportação/recifragem** — esta é a limitação central. Na prática, a migração exige apoio
   técnico (um script pontual usando `DataProtector.decrypt_text(valor, purpose=...)` no
   ambiente antigo) ou o recadastro manual dos pacientes ativos no ambiente novo.
5. **Recadastre no ambiente novo:** pacientes reinseridos passam a ser cifrados com a chave
   nova; a coleta biométrica precisa ser refeita conforme o fluxo normal de cadastro.
6. **Arquive o ambiente antigo:** gere um último dump, guarde-o com a chave antiga (agora
   apenas para fins de auditoria histórica) em mídia isolada, e desative o ambiente.
7. **Invalide credenciais colaterais:** senhas do PostgreSQL, senha do administrador da
   aplicação e quaisquer credenciais que circularam junto com a chave.

> **Nota Windows/DPAPI:** no cenário Windows local (`APP_ENCRYPTION_BACKEND=dpapi`), a
> proteção deriva da conta do Windows, não apenas da `APP_SECRET_KEY` — dumps **não são
> restauráveis em outra máquina/conta**. Para produção e backups portáveis,
> use `APP_ENCRYPTION_BACKEND=software` (recomendação do próprio `.env.example`).

---

## 2. Backup agendado

### 2.1. O que entra e o que não entra no dump

O script de backup gera um dump SQL puro do PostgreSQL (restaurável com `psql`). Ele **não
inclui**:

- a `APP_SECRET_KEY` (nem `data/app_secret.key`) — ver seção 1.3;
- a pasta `exports/` — comprovantes de atendimento cifrados (`.brec`), que no Compose vivem
  no volume `presenca_exports`.

Esses dois itens são respaldados **no mesmo ciclo**, mas em destinos separados: a chave no
cofre (raramente muda), o `exports/` junto do dump.

### 2.2. Agendamento no Linux (cron)

Pré-requisito: o script `scripts/backup_postgres.sh` roda **no host** e precisa de `pg_dump`
e de acesso TCP ao banco. Como o `docker-compose.yml` não publica a porta do PostgreSQL por
padrão, descomente no compose a publicação em loopback (`127.0.0.1:5432:5432`, já indicada
em comentário no próprio arquivo) — nunca publique a porta na rede. Alternativa sem publicar
a porta: executar `pg_dump` dentro do container `db` (o dump sai por `stdout`); o wrapper
abaixo assume o caminho com a porta em loopback, que reaproveita o script versionado.

Crie o wrapper `/opt/presenca-clinica/scripts/backup-diario.sh` (ajuste o caminho do projeto
e o DSN; o arquivo contém a senha do banco — `chmod 700` e dono restrito):

```bash
#!/usr/bin/env bash
# Backup diário do Presença Clínica: dump do PostgreSQL + cópia de exports/.
# Agendado via cron (ver linha abaixo). Qualquer falha aborta com erro no log.
set -euo pipefail

cd /opt/presenca-clinica

# DSN alcançável a partir do host (porta 5432 publicada em 127.0.0.1 no compose).
export PRESENCA_DATABASE_URL="postgresql://presenca:SENHA@127.0.0.1:5432/presenca_clinica"

# O script imprime na primeira linha a pasta criada (backups/postgresql-<timestamp>).
DESTINO="$(./scripts/backup_postgres.sh | head -n 1)"

# Verificação de sucesso: o dump existe e não está vazio.
test -s "${DESTINO}/backup_postgresql.sql"

# Copia os comprovantes cifrados do volume exports/ do container `app`.
docker compose cp app:/app/exports "${DESTINO}/exports"

echo "OK $(date -Is) ${DESTINO}"
```

Agende às 02:00, todos os dias, no `crontab` do usuário que opera o Compose (`crontab -e`):

```cron
0 2 * * * /opt/presenca-clinica/scripts/backup-diario.sh >> /var/log/presenca-backup.log 2>&1
```

**Conferência diária:** a última linha de `/var/log/presenca-backup.log` deve começar com
`OK` e a data corrente. Se não começar, trate como falha de backup no mesmo dia (a rotina
usa `set -euo pipefail`, então qualquer erro interrompe antes do `OK`).

### 2.3. Agendamento no Windows (schtasks)

Crie o wrapper `C:\presenca-clinica\scripts\backup-diario.ps1` (contém o DSN com senha —
restrinja a ACL do arquivo ao usuário da tarefa):

```powershell
# Backup diário do Presença Clínica (Windows): dump do PostgreSQL + cópia de exports\.
$ErrorActionPreference = "Stop"
Set-Location "C:\presenca-clinica"

$env:PRESENCA_DATABASE_URL = "postgresql://presenca:SENHA@localhost:5432/presenca_clinica"

# O script imprime na primeira linha a pasta criada (backups\postgresql-<timestamp>).
$saida = .\scripts\backup_postgres.ps1
$pasta = $saida | Select-Object -First 1

# Verificação de sucesso: o dump existe e não está vazio.
$dump = Join-Path $pasta "backup_postgresql.sql"
if (-not (Test-Path $dump) -or (Get-Item $dump).Length -eq 0) {
    throw "Dump ausente ou vazio em $pasta"
}

# Copia os comprovantes cifrados (execução direta no host: exports\ é pasta local).
Copy-Item -Recurse -Force "exports" (Join-Path $pasta "exports")

"OK $(Get-Date -Format o) $pasta" | Add-Content "C:\presenca-clinica\backups\backup.log"
```

Registre a tarefa agendada (executada sob uma conta de serviço dedicada; o `/RP` pede a
senha da conta no momento do registro):

```powershell
schtasks /Create /TN "Presença Clínica - backup diario" /SC DAILY /ST 02:00 `
  /TR "pwsh.exe -NoProfile -ExecutionPolicy Bypass -File C:\presenca-clinica\scripts\backup-diario.ps1" `
  /RU DOMINIO\conta_de_servico /RP
```

> **Atenção (Windows + DPAPI):** se o backend de cifra for DPAPI (default no Windows com
> `APP_ENCRYPTION_BACKEND=auto`), o dump só decifra na **mesma máquina e conta** de origem.
> O teste de restore em outra máquina validará a estrutura, mas não o conteúdo cifrado.
> Ver nota na seção 1.5.

### 2.4. Política de retenção sugerida

| Nível | Quantidade | Origem |
|-------|-----------|--------|
| Diários | 7 mais recentes | Rotina das 02:00 |
| Semanais | 4 mais recentes | Cópia do backup de domingo para uma pasta `semanais/` |
| Mensais | 12 mais recentes | Cópia do backup do dia 1º para uma pasta `mensais/` |

Exemplo de expurgo dos diários com mais de 7 dias (execute **depois** de promover as cópias
semanal/mensal do período):

```bash
find /opt/presenca-clinica/backups -maxdepth 1 -type d -name 'postgresql-*' -mtime +7 -exec rm -rf {} +
```

Guarde ao menos um nível de retenção em mídia ou host distinto do servidor da aplicação —
um backup no mesmo disco do banco não protege contra falha do disco.

### 2.5. Teste de restore periódico (mensal)

Um backup que nunca foi restaurado não é um backup confiável. Uma vez por mês, restaure o
dump mais recente em um **banco descartável** — nunca por cima da produção:

```bash
./scripts/restore_postgres.sh \
    --backup-path backups/postgresql-AAAAMMDD-HHMMSS \
    --target-database-url "postgresql://postgres:senha@127.0.0.1:5432/restore_check" \
    --create-target
```

- `--create-target` cria o banco de destino (e falha se ele já existir).
- O restore roda com `ON_ERROR_STOP=1`: qualquer erro interrompe a execução; comandos anteriores podem já ter sido confirmados.

> Se a restauração falhar, o banco de destino pode estar parcialmente restaurado.
> Não o coloque em operação: refaça a recuperação em destino preparado e valide
> o resultado. `ON_ERROR_STOP` não envolve todo o dump em uma transação.


Valide estrutura e volume (contagens de `users`, `patients`, `audit_logs` — consultas prontas
em `scripts/BACKUP-RESTORE.md`), registre o resultado no log de operação e descarte o banco:

```bash
psql "postgresql://postgres:senha@127.0.0.1:5432/postgres" -c "DROP DATABASE restore_check;"
```

No Windows, o equivalente é `scripts\restore_postgres.ps1 -BackupPath ... -TargetDatabaseUrl ... -CreateTarget`.

---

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
2. **Preserve um dump imediatamente** (`scripts/backup_postgres.sh` para uma pasta fora do
   ciclo normal, em mídia isolada) e guarde os logs do período.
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

Ambos os endpoints dispensam validação de Host, redirect HTTPS e as guardas de setup —
podem ser consultados por IP, direto no backend, por ferramentas externas de monitoramento.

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

Agende fora do horário assistencial (o backup roda às 02:00; uma janela no início da manhã,
após o backup do dia, deixa um ponto de restauração recente). Uma atualização típica leva
minutos; reserve margem para o rollback.

Efeitos colaterais conhecidos de reiniciar o container `app`: os contadores de rate limit
(em memória) zeram; as sessões de login persistem no PostgreSQL e continuam válidas.

### 5.2. Procedimento

```bash
cd /opt/presenca-clinica

# 1. Ponto de restauração: backup imediatamente antes (além do backup noturno).
./scripts/backup-diario.sh

# 2. Preserve a imagem atual para rollback (confirme o nome com `docker images`).
docker tag presenca-clinica-app:latest presenca-clinica-app:pre-atualizacao-$(date +%Y%m%d)

# 3. Obtenha a nova versão do código e reconstrua/suba.
git pull
docker compose pull db
docker compose up -d --build
```

**O schema migra sozinho no boot:** a aplicação executa `initialize_runtime()` ao subir, que
chama `init_database()` — idempotente: cria o que falta e não destrói o que existe. Não há
passo manual de migração de banco.

### 5.3. Verificação pós-atualização

```bash
docker compose ps                          # app e db "Up"/"healthy"
curl -fsS http://127.0.0.1:8000/health     # {"status":"ok"}
curl -fsS http://127.0.0.1:8000/readyz     # {"status":"ready",...}
```

Depois: verificação da cadeia de auditoria (seção 3.1) e um login de teste com MFA na
interface, confirmando o fluxo principal (buscar um paciente, abrir o painel).

### 5.4. Rollback

1. Volte a imagem anterior:
   ```bash
   docker tag presenca-clinica-app:pre-atualizacao-AAAAMMDD presenca-clinica-app:latest
   docker compose up -d
   ```
   (ou `git checkout` da tag/commit anterior seguido de `docker compose up -d --build`).
2. Como `init_database()` é aditivo, estruturas criadas pela versão nova permanecem no banco
   e normalmente não incomodam a versão anterior. **Se a versão nova gravou dados
   incompatíveis** ou o comportamento seguir errado após voltar a imagem, promova o restore
   do backup do passo 1 — sempre em banco novo, validado antes de apontar a aplicação
   (seção 2.5), nunca por cima da produção.
3. Registre no log de operação: versão de origem, versão de destino, motivo do rollback.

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
6. Avalie a janela de perda (RPO): com backup diário às 02:00, perde-se no pior caso o
   movimento desde a última 02:00. Comunique a recepção sobre registros a relançar e informe
   o DPO se houver perda de dados pessoais.
7. Investigue a causa (disco, queda de energia, falha do host) antes de considerar o
   incidente encerrado.

---

## 7. Tabela consolidada de rotinas

| Frequência | Rotina | Referência |
|------------|--------|------------|
| Diária (02:00, automática) | Backup: dump do PostgreSQL + cópia de `exports/` | Seção 2.2 / 2.3 |
| Diária (manual, minutos) | Conferir a linha `OK` do log de backup e o espaço em disco | Seções 2.2 e 4.2 |
| Semanal | Verificar a cadeia de auditoria (`verify_chain`) | Seção 3.1 |
| Semanal | Conferir `/readyz`, `docker compose ps` e logs de erro do período | Seção 4 |
| Mensal | Teste de restore em banco descartável (`--create-target`) + validação + descarte | Seção 2.5 |
| Mensal | Promover cópias semanais/mensais e expurgar diários antigos (retenção 7/4/12) | Seção 2.4 |
| Mensal | Conferir a custódia da chave no cofre (existe, acessível, acesso registrado) | Seção 1.3 |
| A cada atualização | Backup prévio, atualização, verificação pós-deploy (health, readyz, cadeia, login) | Seção 5 |
| Semestral (sugestão) | Ensaio completo de recuperação: restore + chave vinda do cofre em ambiente limpo | Seções 1 e 2 |
| Sob demanda | Resposta a incidente: preservar evidência, acionar DPO, linha do tempo | Seção 6 |
