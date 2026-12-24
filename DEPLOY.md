# Guia de Implantação — Presença Clínica (Linux + Docker)

Este guia descreve como implantar o **Presença Clínica** em infraestrutura Linux
externa usando contêineres Docker. A aplicação é Flask + Jinja servida por
Waitress (WSGI), com persistência em PostgreSQL via psycopg 3.

> **Criptografia em repouso em Linux:** o DPAPI do Windows **não existe** em Linux.
> Em Linux a aplicação cifra os campos de PII do banco com o **envelope de
> software AES-256-GCM** (backend `software`, selecionado automaticamente), que
> **exige `APP_SECRET_KEY` forte** — é dela que as chaves derivam. Mantenha
> `APP_ENCRYPT_DATA_AT_REST=true` (o default). Desligar a cifra em produção
> exige o override explícito `APP_ALLOW_PLAINTEXT_AT_REST=true` (a aplicação
> recusa subir sem ele) e só faz sentido com cifra de infraestrutura (TDE).

---

## 1. Pré-requisitos

- Docker Engine 24+ e Docker Compose v2 (`docker compose`, não `docker-compose`).
- Acesso de rede ao host onde a aplicação ficará exposta.
- Um proxy reverso com TLS na frente (nginx/traefik) — ver seção HTTPS.
- Para backup/restore manual: `pg_dump`, `psql` e `createdb` (cliente PostgreSQL)
  no host, ou execute-os dentro do container `db`.

---

## 2. Passo a passo

### 2.1. Configurar o ambiente

Copie o exemplo de variáveis e edite o `.env` real (que **não** é versionado):

```bash
cp .env.example .env
```

Gere uma `APP_SECRET_KEY` forte e cole no `.env`:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Ajuste no `.env`, no mínimo:

- `APP_SECRET_KEY` — o valor gerado acima (**obrigatório**).
- `PRESENCA_DATABASE_URL` — deve apontar para o serviço `db` do compose, **usando o
  host `db`** (não `localhost`), por exemplo:
  ```
  PRESENCA_DATABASE_URL=postgresql://presenca:SUA_SENHA@db:5432/presenca_clinica
  ```
- `APP_ENV=production`.
- `APP_REQUIRE_HTTPS=true`, `APP_FORCE_COOKIE_SECURE=true` e
  `APP_PUBLIC_BASE_URL=https://presenca.example.test` (substitua pelo endereço
  configurado no proxy da instituição; `APP_TRUST_PROXY_HEADERS`/CIDRs conforme seção 3).
- `APP_SETUP_ENABLED=false`. Para o primeiro administrador, defina
  `APP_ADMIN_USERNAME` e `APP_ADMIN_PASSWORD`; remova essas credenciais de bootstrap
  depois de confirmar o primeiro acesso.
- `APP_BIOMETRIC_PROVIDER=integracao.leitor:LeitorExemplo`, após instalar
  o conector real, e `APP_ALLOW_MOCK_BIOMETRICS=false`. O nome é exemplo: use o
  módulo/classe fornecido pelo integrador. Consulte [configurar leitor](docs/configurar-leitor.md).
  Para testar o simulador, use a [instalação local](docs/implantacao-local.md)
  em modo de desenvolvimento.
- `APP_ENCRYPT_DATA_AT_REST=true` e `APP_ENCRYPTION_BACKEND=software` para uma
  instalação nova com backups portáveis, preservando chave e contextos configurados.

Defina também, no `.env` (consumidas pelo `docker-compose.yml`), as credenciais
do Postgres **coerentes com o DSN acima**:

```
POSTGRES_USER=presenca
POSTGRES_PASSWORD=SUA_SENHA
POSTGRES_DB=presenca_clinica
```

### 2.2. Subir os contêineres

```bash
docker compose up -d --build
```

O serviço `app` só inicia depois que o `db` passa no healthcheck (`pg_isready`).
A aplicação cria/migra o schema no `initialize_runtime()` ao subir.

Verifique a saúde:

```bash
docker compose ps
curl -fsS http://127.0.0.1:8000/health    # liveness  -> {"status":"ok"}
curl -fsS http://127.0.0.1:8000/readyz    # readiness -> {"status":"ready"} (checa o banco)
```

### 2.3. Criar o primeiro administrador

**Em Docker, use o bootstrap por variáveis de ambiente** — é o único caminho
que funciona na prática. Preencha no `.env` antes de subir:

```
APP_ADMIN_USERNAME=admin
APP_ADMIN_PASSWORD=uma-senha-forte
```

O primeiro admin é criado na inicialização. Depois, **remova essas variáveis**
do `.env` e recrie o container (`docker compose up -d`).

> **Por que a UI `/setup` não serve aqui:** a rota exige que a conexão chegue
> com origem de loopback real (127.0.0.1) e sem headers de proxy. Dentro de um
> container, o tráfego vindo do host — mesmo via porta publicada em
> `127.0.0.1:8000` ou túnel SSH — chega com o IP do gateway da bridge Docker
> (172.x.x.x), então `/setup` recusa por design. A rota continua útil apenas em
> execução direta no host (sem container), como no cenário Windows de
> `docs/implantacao-local.md`.

---

## 3. Variáveis de ambiente

A **fonte de verdade** é o `.env.example` (todas as variáveis `APP_*` e os limites
de sessão/rate limit estão lá, comentadas). Resumo do essencial:

### Obrigatórias (produção)

| Variável | Descrição |
|----------|-----------|
| `PRESENCA_DATABASE_URL` | DSN do PostgreSQL (host `db` no compose). |
| `APP_SECRET_KEY` | Segredo forte (HMAC de sessões/tokens/auditoria **e** envelope AES-GCM). Em `production`, se vazio, a aplicação se recusa a assinar sessões. |
| `APP_ENV` | `production`. |
| `APP_ENCRYPT_DATA_AT_REST` | `true` (default). Em Linux o backend `software` (AES-256-GCM) cifra os campos do banco; `false` em produção exige `APP_ALLOW_PLAINTEXT_AT_REST=true` explícito. |
| `APP_ENCRYPTION_BACKEND` | `auto` (default) resolve para `software` em Linux e `dpapi` em Windows. Use `software` explícito quando quiser dumps portáveis entre máquinas. |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | Credenciais do serviço `db`, coerentes com `PRESENCA_DATABASE_URL`. |

### Obrigatórias quando atrás de proxy / HTTPS

| Variável | Descrição |
|----------|-----------|
| `APP_REQUIRE_HTTPS` | `true` em produção (default já é `true` quando `APP_ENV=production`). |
| `APP_PUBLIC_BASE_URL` | URL pública canônica `https://host[:porta]` (sem path/query). Obrigatória quando `APP_REQUIRE_HTTPS=true`. |
| `APP_TRUST_PROXY_HEADERS` | `true` **somente** com proxy confiável que sobrescreve `X-Forwarded-For`. |
| `APP_TRUSTED_PROXY_CIDRS` | CIDRs dos proxies confiáveis (CSV), quando o item acima for `true`. |

### Opcionais relevantes

| Variável | Default | Descrição |
|----------|---------|-----------|
| `APP_HOST` | `0.0.0.0` (no container) | Interface de escuta do Waitress. |
| `APP_PORT` | `8000` | Porta da aplicação. |
| `APP_FORCE_COOKIE_SECURE` | acompanha `APP_REQUIRE_HTTPS` | Força `Secure` nos cookies. |
| `APP_SETUP_ENABLED` | desligado em produção | Kill switch de `/setup`. |
| `APP_ENABLE_ACCESS_LOGS` | `false` | Log estruturado de acesso por requisição (sem PII). |
| `APP_ALLOW_MOCK_BIOMETRICS` | `false` | Permite subir em produção com biometria simulada (demo consciente). |
| `APP_BIOMETRIC_PROVIDER` | vazio (mock) | Classe do leitor biométrico real, formato `modulo:Classe` — ver `docs/integracao-biometrica.md`. |
| `APP_ALLOW_DEMO_SEED` | `false` | Libera os scripts de seed de dados fictícios em produção (demonstração consciente). |
| `SESSION_IDLE_MINUTES` / `SESSION_ABSOLUTE_MINUTES` / `REAUTH_WINDOW_MINUTES` | 15 / 240 / 10 | Janela de sessão e reautenticação. |
| `RATE_LIMIT_*` | ver `.env.example` | Limites de requisição em memória. |
| `LOGIN_FAILURE_*`, `LOGIN_LOCKOUT_MINUTES` | ver `.env.example` | Falhas e bloqueios persistidos no PostgreSQL. |

> **TLS direto não é suportado** pelo Waitress: definir `APP_TLS_CERTFILE` /
> `APP_TLS_KEYFILE` faz a aplicação **recusar subir** com mensagem explícita.
> Termine TLS no proxy reverso.

---

## 4. HTTPS e proxy reverso

A terminação TLS acontece **no proxy reverso** (nginx/traefik), não na aplicação.
Topologia recomendada:

```
Cliente --HTTPS--> [proxy reverso: nginx/traefik] --HTTP--> [container app:8000]
```

No `.env`, quando atrás de proxy:

```
APP_REQUIRE_HTTPS=true
APP_PUBLIC_BASE_URL=https://presenca.example.test
APP_TRUST_PROXY_HEADERS=true
APP_TRUSTED_PROXY_CIDRS=172.16.0.0/12     # ver nota sobre o CIDR abaixo
```

- **O CIDR precisa cobrir o IP com que o PROXY chega até a aplicação** — não a
  rede externa do proxy. Com o proxy em outro container do mesmo compose (ou no
  host), o `REMOTE_ADDR` visto pelo app é o IP da bridge Docker (tipicamente na
  faixa `172.16.0.0/12`). Para descobrir o valor real:
  ```bash
  docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' <container-do-proxy>
  ```
  Se o CIDR não casar, o app ignora `X-Forwarded-Proto` e o redirect HTTPS
  entra em **loop infinito** — esse é o sintoma clássico de CIDR errado.
- `APP_PUBLIC_BASE_URL` evita que o redirect HTTPS confie no header `Host` do
  cliente (mitigação C-03). Deve ser `https://...`, sem path/query/fragment.
- Configure o proxy para enviar `X-Forwarded-Proto` e `X-Forwarded-For`. Só
  ligue `APP_TRUST_PROXY_HEADERS=true` se o proxy **sobrescreve** esses headers;
  caso contrário, há bypass de rate limit por IP.
- Não publique a porta `8000` diretamente na internet/rede ampla — exponha-a só
  ao proxy. Por padrão o compose publica em `127.0.0.1:8000` (ver
  `APP_PUBLISH_HOST` / `APP_PUBLISH_PORT`).

Exemplo mínimo de `server` block do nginx (terminação TLS + headers):

```nginx
server {
    listen 443 ssl;
    server_name presenca.example.test;

    ssl_certificate     /etc/nginx/tls/presenca.crt;
    ssl_certificate_key /etc/nginx/tls/presenca.key;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host              $host;
        proxy_set_header X-Forwarded-For   $remote_addr;   # sobrescreve, não anexa
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}

server {
    # Redireciona HTTP para HTTPS já no proxy (o app também o faria, mas
    # resolver aqui evita uma ida ao backend).
    listen 80;
    server_name presenca.example.test;
    return 301 https://$host$request_uri;
}
```

---

## 5. Backup e restauração

Use os scripts Bash em `scripts/` (equivalentes aos `.ps1` do Windows).

### Backup

```bash
PRESENCA_DATABASE_URL="postgresql://presenca:SENHA@HOST:5432/presenca_clinica" \
  ./scripts/backup_postgres.sh            # grava em backups/postgresql-<timestamp>/
```

Formato: SQL puro (`pg_dump --file`), restaurável com `psql`.

### Restauração validada

**Nunca restaure por cima do banco de produção.** Restaure em um banco novo e só
então promova/aponte a aplicação.

```bash
./scripts/restore_postgres.sh \
    --backup-path backups/postgresql-20260529-020020 \
    --target-database-url "postgresql://postgres:senha@localhost:5432/restore_check" \
    --create-target
```

- `--create-target` cria o banco de destino antes de restaurar (falha se existir).
- O restore roda com `ON_ERROR_STOP=1`: qualquer erro interrompe a execução; comandos anteriores podem já ter sido confirmados.

> Se a restauração falhar, o banco de destino pode estar parcialmente restaurado.
> Não o coloque em operação: refaça a recuperação em destino preparado e valide
> o resultado. `ON_ERROR_STOP` não envolve todo o dump em uma transação.


### O que NÃO entra no dump

O dump cobre **apenas o banco PostgreSQL**. **Não inclui:**

- `APP_SECRET_KEY` / `data/app_secret.key` — chave do envelope de software.
- `exports/` — comprovantes de atendimento cifrados (`.brec`).

> Os campos sensíveis ficam cifrados no banco (`enc:v2:...`). **Restaurar o dump
> sem a mesma `APP_SECRET_KEY` e contexto torna o PII indecifrável.** Faça backup
> da chave e do volume `exports/` **separadamente**, no mesmo ciclo, em cofre
> distinto do dump. Consulte também `scripts/BACKUP-RESTORE.md`.

---

## 6. Tradeoffs e limitações conhecidas

- **O rate limiter é em memória** (as sessões ficam no PostgreSQL e sobrevivem
  a restart). Consequências:
  - Reiniciar o container `app` zera os contadores de rate limit — as sessões
    de login continuam válidas.
  - **Não escala horizontalmente:** com múltiplas instâncias, o rate limit por
    origem/sessão não é compartilhado entre elas. **Rode UMA única instância de
    `app`** (não use `docker compose up --scale app=N`) ou adote um store
    externo (ex.: Redis) antes de escalar. O lockout de login persiste em banco
    e continua valendo mesmo com réplicas.
- **Biometria simulada por padrão** (`MockBiometricProvider`). Em
  `APP_ENV=production` a aplicação recusa subir com o mock, a menos que
  `APP_ALLOW_MOCK_BIOMETRICS=true` (demo institucional consciente). Hardware
  real: implemente a interface `BiometricProvider` e aponte
  `APP_BIOMETRIC_PROVIDER=modulo:Classe` — **sem alterar o código do sistema**
  (contrato completo em `docs/integracao-biometrica.md`).
- **Segundo fator (MFA/TOTP) obrigatório** no login para todos os papéis. No primeiro
  acesso o usuário cadastra o TOTP (QR + códigos de backup); logins seguintes exigem o
  código. A recuperação (perda do dispositivo + códigos de backup) é feita por um admin
  em `/users/reset-mfa` (com reauth), que zera o MFA e força novo cadastro. Não há
  autosserviço de reset por design (seria um bypass do MFA).
- **HTTPS depende do proxy** (Waitress não termina TLS).

---

## 7. Checklist de produção

- [ ] `APP_ENV=production`.
- [ ] `APP_SECRET_KEY` forte (32+ bytes), guardada em cofre, **não** versionada.
- [ ] `APP_ENCRYPT_DATA_AT_REST=true` (default) — em Linux o envelope de software
      AES-256-GCM cifra os campos do banco; confirme nos dados um prefixo
      `enc:v2:sw:` após o primeiro cadastro.
- [ ] HTTPS no proxy reverso; `APP_REQUIRE_HTTPS=true` + `APP_PUBLIC_BASE_URL`
      (`https://...`) + `APP_TRUST_PROXY_HEADERS`/`APP_TRUSTED_PROXY_CIDRS`.
- [ ] Porta `8000` exposta apenas ao proxy (não à rede ampla).
- [ ] `/setup` desligado após criar o admin (`APP_SETUP_ENABLED` removido/`false`);
      `APP_ADMIN_PASSWORD` removida do `.env` após o bootstrap.
- [ ] Backup automatizado do banco (`backup_postgres.sh`) **e**, separadamente,
      da `APP_SECRET_KEY` e do volume `exports/`. Restauração testada.
- [ ] Conta/usuário dedicado para a aplicação (o container já roda como não-root).
- [ ] Monitoramento: `/readyz` para readiness (checa PostgreSQL → 200/503) no
      orquestrador/balanceador; `/health` para liveness (sempre `ok`). O
      `HEALTHCHECK` do container usa `/health`.
- [ ] `APP_ENABLE_ACCESS_LOGS=true` se quiser logs de acesso estruturados.
- [ ] Antes de promover um restore, validar a cadeia de auditoria
      (`AuditService.verify_chain()`).
