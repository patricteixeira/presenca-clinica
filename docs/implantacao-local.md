# Implantação local (Windows) — Presença Clínica

> **Limite desta versão**. A simulação só funciona em ambiente local com
> dados fictícios. Produção exige preparação separada da base e recusa o
> texto do simulador. Configurar uma classe de leitor ainda exige integrar
> e homologar o canal autenticado de captura. Consulte o
> [aceite atual](aceite-seguranca.md) e o [guia de implantação](../DEPLOY.md).

Guia para subir o **Presença Clínica** localmente em **Windows**, a plataforma
principal do projeto. Cobre instalação, configuração de ambiente, banco de dados,
execução, criptografia em repouso (DPAPI ou envelope de software), backup/restore,
observabilidade e os erros mais comuns.

> **Containers / Linux:** este documento trata de operação **local em Windows**.
> Para implantação com Docker/Linux (build da imagem, `docker compose`, variáveis por serviço),
> consulte o [`DEPLOY.md`](../DEPLOY.md) na raiz do repositório — não duplicado aqui.

> **Fonte autoritativa de variáveis:** o catálogo completo de variáveis de ambiente,
> com defaults e ressalvas, está em [`.env.example`](../.env.example). Este guia
> destaca as obrigatórias e as importantes; em caso de dúvida, o `.env.example` e o
> `app/config.py` mandam.

---

## 1. Pré-requisitos

- **Python** compatível com o projeto (com `pip`). Verifique com `python --version`.
- **PostgreSQL** instalado localmente (testado em PostgreSQL 18). O instalador do
  Windows traz `psql.exe`, `pg_dump.exe` e `createdb.exe` em
  `C:\Program Files\PostgreSQL\<versão>\bin` — os scripts de backup/restore os
  localizam automaticamente.
- **PowerShell** (o projeto usa sintaxe PowerShell em todos os exemplos).

---

## 2. Instalação das dependências

Na raiz do projeto:

```powershell
python -m pip install -r requirements.txt
```

Instala `psycopg[binary,pool]`, `cryptography`, `waitress`, `Flask`, `pyotp` e
`qrcode` (ver [`requirements.txt`](../requirements.txt)). O servidor de produção é o
**Waitress** — a aplicação **não** sobe sob `wsgiref`.

---

## 3. Configuração de variáveis de ambiente (PowerShell)

As variáveis são lidas do ambiente do processo. No PowerShell, use a sintaxe
`$env:VAR = "valor"`. Defina-as na mesma sessão em que vai rodar a aplicação (ou
persista no perfil do usuário, conforme sua política).

### Obrigatórias

```powershell
# DSN do banco (formato psycopg 3). Sem isto a aplicação não conecta.
$env:PRESENCA_DATABASE_URL = "postgresql://usuario:senha@localhost:5432/presenca_clinica"

# Segredo da aplicação (HMAC de sessões/tokens e cadeia de auditoria).
# OBRIGATÓRIO em production. Gere um valor forte:
#   python -c "import secrets; print(secrets.token_hex(32))"
$env:APP_SECRET_KEY = "<cole-aqui-um-hex-de-64-caracteres>"
```

Sobre `APP_SECRET_KEY`:
- Em **development**, se ficar vazio, um fallback local é gerado e persistido em
  `data\app_secret.key` (apenas para conveniência de dev).
- Em **production**, vazio = falha segura: a aplicação **se recusa a assinar
  sessões**. Sempre defina explicitamente em produção.

### Importantes (ajuste conforme o ambiente)

```powershell
# development | production. Em production muda defaults de segurança: HTTPS
# obrigatório, kill switch do /setup, cookies Secure, guard de biometria simulada.
$env:APP_ENV = "development"

# Host/porta de bind do Waitress.
$env:APP_HOST = "127.0.0.1"
$env:APP_PORT = "8000"

# Banco SEPARADO usado só pela suíte de testes (cria/derruba schema).
$env:APP_TEST_DATABASE_URL = "postgresql://usuario:senha@localhost:5432/presenca_clinica_test"
```

Para os demais grupos — HTTPS/proxy reverso, criptografia em repouso, biometria,
sessão/reautenticação, lockout de login e rate limiting, observabilidade e
bootstrap opcional do primeiro admin — veja o catálogo completo em
[`.env.example`](../.env.example). Os defaults reais vivem em
[`app/config.py`](../app/config.py).

---

## 4. Banco de dados local (dev e teste)

A aplicação **não cria o banco** — apenas o schema dentro de um banco que já existe.
Crie os dois bancos (dev e teste, separados) com o `createdb` do PostgreSQL:

```powershell
$createdb = "C:\Program Files\PostgreSQL\18\bin\createdb.exe"
$env:PGPASSWORD = "senha"

& $createdb --username=postgres --host=localhost presenca_clinica
& $createdb --username=postgres --host=localhost presenca_clinica_test
```

> **Por que um banco de teste separado?** A suíte automatizada **cria e derruba o
> schema** a cada teste, contra um PostgreSQL real (sem mocks). Separe os bancos para impedir que os testes escrevam no ambiente de uso.
> O arquivo `.env.example` lista as duas conexões.

A inicialização do schema (tabelas, sequências, triggers da trilha de auditoria)
acontece de forma explícita quando a aplicação chama `initialize_runtime()` ao subir
— não na importação dos módulos.

---

## 5. Execução

Na sessão PowerShell com as variáveis definidas:

```powershell
python main.py
```

O Waitress sobe em **http://127.0.0.1:8000** (ou no `APP_HOST`/`APP_PORT` que você
configurou). Fluxo de primeiro uso:

1. Sem nenhum usuário cadastrado, **qualquer rota redireciona para `/setup`**.
2. `/setup` cria o **primeiro administrador** e é **restrito a loopback** (só
   acessível a partir da própria máquina, `127.0.0.1`). Em production, `/setup`
   tem kill switch (desligado por padrão — `APP_SETUP_ENABLED`).
3. Criado o admin, use **`/login`** para autenticar.

Alternativa ao `/setup` pela UI: defina `APP_ADMIN_USERNAME`/`APP_ADMIN_PASSWORD`
antes de subir (bootstrap do primeiro admin — ver `.env.example`).

---

## 6. Operação local: arquivos, chave e cuidados

| Caminho | O que é |
|---------|---------|
| `data\` | Diretório de dados locais. |
| `data\app_secret.key` | Fallback **de development** do `APP_SECRET_KEY` (gerado se a variável estiver vazia fora de produção). |
| `exports\` | Comprovantes de atendimento **cifrados** (`.brec`), gerados sob demanda. |

Cuidados:

- **Não versione** `data\` nem `exports\` (segredos e PII cifrada não entram no Git).
- **Restrinja o ACL** desses diretórios à conta de serviço/usuário que roda a
  aplicação. Em produção, `APP_SECRET_KEY` deve vir do cofre da organização, não do
  arquivo local.
- **Backup separado:** a chave (`APP_SECRET_KEY` / `data\app_secret.key`) e os
  comprovantes (`exports\`) **não entram no dump do banco** (ver seção 8). Trate-os
  como artefatos de backup independentes, com o mesmo ciclo de retenção.

---

## 7. Criptografia em repouso

Os campos sensíveis (nome, documento, dados médicos) e os comprovantes são
**cifrados em repouso** em qualquer plataforma. No Windows o backend padrão é o
**DPAPI**; fora dele (ou por escolha explícita), o **envelope de software
AES-256-GCM** derivado de `APP_SECRET_KEY`.

- `APP_ENCRYPT_DATA_AT_REST` — default **`true` em todas as plataformas**.
- `APP_ENCRYPTION_BACKEND` — **`auto`** (default: DPAPI no Windows, envelope de
  software AES-256-GCM fora dele), `dpapi` ou `software`. O backend `software`
  deriva as chaves de `APP_SECRET_KEY` e é **portável entre máquinas** — é o
  recomendado quando os backups precisarem ser restauráveis em outro host.
  Os migradores de boot recifram os formatos de origem que o ambiente ainda
  consegue decifrar. Migre DPAPI na conta/máquina de origem antes de mover o acervo.
- `APP_DPAPI_SCOPE` — **`user`** (default) ou **`machine`**. Define a entropia do
  DPAPI: `user` amarra à conta de usuário; `machine` amarra à máquina.
- `APP_DATA_PROTECTION_CONTEXT` / `APP_DATA_PROTECTION_LEGACY_CONTEXTS` — contexto
  adicional de proteção (ver `.env.example`).

> **Ressalva crítica — portabilidade da chave DPAPI:** a chave do DPAPI é **amarrada
> à conta de usuário e/ou à máquina** (conforme o escopo). Restaurar o banco em
> **outra máquina ou outra conta** sem o mesmo escopo/contexto torna os campos
> cifrados (`enc:v2:dpapi:...`) **indecifráveis**. Planeje migrações de máquina com
> isso em mente: não basta levar o dump do banco.

Campos cifrados aparecem no formato `enc:v2:dpapi:<scope>:<base64>` (DPAPI) ou
`enc:v2:sw:<scope>:<base64>` (envelope de software). A leitura aceita ambos os
formatos independentemente do backend ativo.

---

## 8. Backup e restauração (Windows)

O procedimento operacional completo está no runbook
[`scripts/BACKUP-RESTORE.md`](../scripts/BACKUP-RESTORE.md), apoiado nos scripts
PowerShell:

- [`scripts/backup_postgres.ps1`](../scripts/backup_postgres.ps1) — gera um dump SQL
  puro (`pg_dump --file`) em `backups\postgresql-<timestamp>\`.
- [`scripts/restore_postgres.ps1`](../scripts/restore_postgres.ps1) — restaura com
  `psql` em transação única. Injete `PRESENCA_RESTORE_URL` pelo ambiente.
  Use `-CreateTarget` para criar um banco de ensaio novo.

O backup requer Python e `PRESENCA_DATABASE_URL` no processo da tarefa.
Tanto a origem quanto o destino exigem `sslmode=verify-full` em produção
ou fora do loopback. Use uma pasta com ACL privada.

> **O dump cobre SOMENTE o banco PostgreSQL.** Ele **não inclui** a chave
> (`APP_SECRET_KEY` / `data\app_secret.key`), o contexto/escopo DPAPI, nem o
> diretório `exports\` (comprovantes cifrados). Sem a mesma chave e contexto, o PII
> cifrado **não decifra** após o restore. Faça o backup desses artefatos
> separadamente. Detalhes e a validação pós-restore obrigatória estão no runbook.

---

## 9. HTTPS em produção (TLS no proxy)

O runtime **Waitress não faz TLS**. Em produção, **termine TLS em um proxy reverso**
(IIS, nginx, etc.) e aponte a aplicação para ele:

```powershell
$env:APP_REQUIRE_HTTPS  = "true"
$env:APP_PUBLIC_BASE_URL = "https://presenca.example.test"
```

- Com `APP_ENV=production`, `APP_REQUIRE_HTTPS` já tem default `true`.
- `APP_REQUIRE_HTTPS=true` **exige** `APP_PUBLIC_BASE_URL` (URL pública canônica,
  `https://host[:porta]`, sem path/query/fragment). Isso evita que o redirect HTTPS
  confie no header `Host` enviado pelo cliente (C-03).
- **Não** defina `APP_TLS_CERTFILE`/`APP_TLS_KEYFILE`: o Waitress não as suporta e a
  aplicação **se recusa a subir** se elas estiverem presentes.
- Atrás de proxy, ajuste `APP_TRUST_PROXY_HEADERS` / `APP_TRUSTED_PROXY_CIDRS`
  **somente** quando o proxy reescreve `X-Forwarded-For` de forma confiável (caso
  contrário, abre bypass de rate limit por IP). Ver `.env.example`.

---

## 10. Observabilidade

- **`GET /health`** — *liveness*: checagem rasa, sempre retorna `200` com
  `{"status":"ok"}`. Confirma só que o processo subiu.
- **`GET /readyz`** — *readiness*: checa o PostgreSQL (`SELECT 1`). Retorna `200`
  `{"status":"ready"}` quando o banco responde, ou `503`
  `{"status":"unavailable"}` quando não. Use este para health checks que dependem do
  banco. Ambos os endpoints contornam os guards de Host/HTTPS/setup, para checagem
  externa por IP.
- **`APP_ENABLE_ACCESS_LOGS=true`** — emite um log estruturado de acesso por
  requisição (método, rota, status, duração, `request_id`, fonte, id do ator —
  nunca corpo/PII).
- **Logs em production** saem em **JSON de uma linha**; fora de produção, em formato
  legível. Cada requisição recebe um `request_id` propagado e devolvido no header
  `X-Request-Id` para correlação.

```powershell
$env:APP_ENABLE_ACCESS_LOGS = "true"
python main.py
```

---

## 11. Checklist de validação (antes de operar)

Rode o *validation gate* do projeto; numa árvore saudável, os cinco passos saem
limpos (0 erros):

```powershell
python -m flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics
python -m flake8 . --count --max-complexity=10 --max-line-length=127 --statistics
python -m pyright --pythonplatform Linux app
python -m pyright --pythonplatform Windows app
python -m compileall app tests
```

> O pyright roda duas vezes de propósito: ele resolve `os.name` estaticamente, e
> `app/services/data_protection.py` tem um ramo DPAPI (Windows) e outro de envelope
> de software (Linux). Checar só a plataforma local deixa metade do módulo sem
> análise — e a CI roda em Ubuntu.

Testes (pré-requisito: `APP_TEST_DATABASE_URL` apontando para o banco de **teste**,
separado do de dev). A suíte cria/derruba schema contra um Postgres real, então a
execução completa leva minutos — prefira módulos/casos específicos durante o
desenvolvimento:

```powershell
python -m unittest discover -s tests -v
python -m unittest tests.test_web -v
```

Antes de colocar em uso, valide também a integridade da trilha de auditoria
(`AuditService.verify_chain()`), especialmente após um restore.

---

## 12. Erros comuns e diagnóstico

| Sintoma | Causa provável | Correção |
|---------|----------------|----------|
| Aplicação recusa subir com `DataProtectionError` mencionando DPAPI | `APP_ENCRYPTION_BACKEND=dpapi` forçado fora do Windows | Use `software` (ou deixe `auto`) — em Linux/Mac o envelope AES-256-GCM cifra os campos com `APP_SECRET_KEY`. |
| Aplicação recusa subir com `DataProtectionError` mencionando `APP_ALLOW_PLAINTEXT_AT_REST` | `APP_ENCRYPT_DATA_AT_REST=false` com `APP_ENV=production` | Reative a cifra e deixe `APP_ALLOW_PLAINTEXT_AT_REST=false`. |
| Aplicação recusa subir: `APP_REQUIRE_HTTPS=true exige APP_PUBLIC_BASE_URL definida` | HTTPS exigido sem URL canônica | Defina `APP_PUBLIC_BASE_URL = "https://host[:porta]"` (sem path/query/fragment). |
| Aplicação recusa subir mencionando `APP_TLS_CERTFILE`/`APP_TLS_KEYFILE` | Tentativa de TLS direto no Waitress | Remova essas variáveis; termine TLS no proxy reverso. |
| Em production, sessões não são assinadas / login não persiste | `APP_SECRET_KEY` vazia em production (falha segura) | Defina `APP_SECRET_KEY` com um hex forte (`secrets.token_hex(32)`). |
| Campos aparecem como `enc:v2:dpapi:...` ilegíveis após restore | Restore em outra máquina/conta sem a mesma chave/contexto DPAPI | Restaure na mesma conta/máquina com o mesmo escopo e contexto; a chave DPAPI não é portável. |
| Testes destruindo dados ou falhando ao criar schema | `APP_TEST_DATABASE_URL` ausente ou apontando para o banco de dev | Use um banco de teste **separado**. |
| `pg_dump.exe`/`psql.exe` não encontrado nos scripts | PostgreSQL não instalado ou fora do PATH/`Program Files` | Instale o PostgreSQL ou ajuste o PATH; os scripts procuram em `C:\Program Files\PostgreSQL`. |

---

## Referências

- [`.env.example`](../.env.example) — catálogo completo de variáveis (fonte autoritativa).
- [`app/config.py`](../app/config.py) — defaults reais.
- [`docs/manutencao/`](manutencao/README.md) — manual de manutenção técnica: stack,
  anatomia do código, segurança, receitas de alteração e histórico de decisões.
- [`DEPLOY.md`](../DEPLOY.md) — implantação com Docker/Linux.
- [`scripts/BACKUP-RESTORE.md`](../scripts/BACKUP-RESTORE.md) — runbook de backup/restauração.
