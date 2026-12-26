# Arquitetura — Presença Clínica

> Documento de referência da arquitetura **real e atual** do sistema. Última
> revisão alinhada ao código em `app/` (junho de 2026). Fonte de verdade: o código
> em `app/`. Quando este documento divergir do código, o código vence.

## 1. Visão geral e contexto

**Presença Clínica** acompanha a frequência de pacientes. A aplicação web
reúne cadastro, registro de presença, comprovantes e auditoria. A configuração
de demonstração usa um simulador de biometria e uma instância local.
O [contrato de identidade](identidade.md) descreve a identificação de cada
saída, o vínculo com a unidade do paciente e o isolamento da instalação.

Características operacionais:

- Cadastro de pacientes com dados da ficha imprimível, foto por webcam e matrícula
  biométrica simulada.
- Remoção de paciente por **anonimização lógica** (não exclusão física), preservando
  o histórico de presenças para auditoria.
- Registro de presença a partir da amostra biométrica cadastrada, com **comprovante
  cifrado em repouso**.
- Usuários internos com **RBAC** por papel (`admin`, `recepcao`, `auditoria`) e
  controle horizontal por **unidade de atendimento** (A-08).
- **Reautenticação por escopo** para ações sensíveis (administração de usuários,
  auditoria, comprovantes, remoção de paciente).
- **Trilha de auditoria** com hash encadeado, para detectar alterações na sequência de eventos.

Na recepção, a busca utiliza a paginação de Pacientes. A seleção por ID
confere unidade e situação no PostgreSQL antes de abrir os identificadores
da pessoa escolhida. O registro continua validando a biometria sob bloqueio
do paciente. Veja o [contrato do atendimento](fluxo-recepcao.md).

## 2. História da camada web (contexto importante)

A camada web foi originalmente escrita à mão em Python puro: servidor `wsgiref`,
roteamento manual, ~23 classes `Web*Mixin` compostas por herança múltipla e HTML
construído com f-strings. O acoplamento implícito entre mixins tornava cada mudança
arriscada.

Essa camada foi **totalmente migrada para Flask + Jinja** pelo padrão *strangler*
(concluída em 2026-05-29). **Não há mais roteamento manual, templating em strings
nem composição de mixins** no app — o teste arquitetural `tests/test_architecture.py`
proíbe qualquer `*Mixin` no código da aplicação. Este documento descreve apenas a
arquitetura Flask atual; mixins e o dispatcher legado são história, não estado atual.

As referências a `legacy_app` e `LEGACY_APP` no Flask apontam para uma
instância de `PresencaClinicaWebApp`, o adaptador WSGI da aplicação.

## 3. Arquitetura em camadas

| Camada | Arquivos | Responsabilidade |
|--------|----------|------------------|
| Entrypoint / ciclo de vida WSGI | `main.py` → `app/web.py` | Sobe o servidor Waitress, valida ambiente, inicializa runtime, delega WSGI ao Flask |
| App factory Flask | `app/factory.py` | `before_request`/`after_request`, error handlers, `context_processor`, registro de blueprints |
| Controles HTTP compartilhados | `app/blueprints/access.py` e `app/web_render.py` | Permissão, CSRF e reautenticação das operações e da administração. Respostas e redirecionamentos comuns. |
| Blueprints (rotas) | `app/blueprints/{public,auth,mfa,operations,admin}.py` | Todas as rotas HTTP, em Jinja puro |
| Templates | `app/templates/**` | `layout.html`, `_macros.html`, páginas e `error.html` |
| Helpers web | `app/web_security.py`, `app/web_support.py`, `app/web_render.py`, `app/web_common.py`, `app/web_view_styles.py` | Segurança de requisição, serialização/máscaras, builders de resposta, constantes de rota, CSS |
| Serviços (domínio) | `app/services/*` | Regras de negócio: auth, pacientes, presença, auditoria, biometria, proteção de dados, rate limiter |
| Persistência | `app/database.py`, `app/services/*_repository.py` | Pool psycopg 3, schema, repositórios, índices cegos |

### 3.1 Entrypoint e ciclo de vida — `app/web.py`

`PresencaClinicaWebApp` é um **adaptador WSGI fino**: instancia os serviços
(`PatientService`, `AttendanceService`, `AuthService`, `AuditService`,
`InMemoryRateLimiter`), constrói o app Flask interno via `create_flask_app(self)` e seu
`__call__` delega direto para `self._flask_app.wsgi_app`. Interface pública preservada:
`PresencaClinicaWebApp(...)`, `initialize_runtime()`, `__call__(environ, start_response)`,
`run_server()`, `run_from_environment()`.

O servidor é o **Waitress** (`waitress.serve`), configurado com 8 threads,
`connection_limit=100`, `channel_timeout=30`, `max_request_header_size=8192`,
`max_request_body_size=262144` e `expose_tracebacks=False`. Antes de subir,
`_validate_runtime_environment()` recusa configurações inconsistentes: `APP_TLS_CERTFILE`/
`APP_TLS_KEYFILE` não são suportadas (TLS deve ser terminado em proxy/IIS/nginx); e
`APP_REQUIRE_HTTPS=true` exige `APP_PUBLIC_BASE_URL` com esquema `https://`.

### 3.2 App factory — `app/factory.py`

`create_flask_app(legacy_app)` cria o Flask app e conecta tudo:

- **`before_request`** (`_before_request`): gera `request_id` (correlação de logs),
  lê cookies, resolve `is_secure_request`/`client_source`, e aplica, em ordem, as
  guardas: validação de **Host** (C-03), **redirect HTTPS**, **rate limiting** e,
  por fim, carrega `g.auth_session` e aplica as guardas de **setup/login**.
- **`after_request`** (`_apply_security_headers`): aplica cabeçalhos de segurança via
  `setdefault`, injeta `X-Request-Id` e emite o access log estruturado quando ligado.
- **`errorhandler`** 400/403/404/500: renderiza `error.html` com shell deslogado.
- **`context_processor`**: injeta o contexto do shell em todo template
  (`auth_session`, flags `can_*` de permissão, `role_label`, `active_path` etc.).
- **Jinja globals**: constantes de marca e rotas de assets.

Conjuntos de caminhos relevantes definidos na factory:

- `PUBLIC_FLASK_PATHS` — rotas sem sessão (`/login`, `/setup`, assets, health).
- `SETUP_BYPASS_PATHS` — dispensam o redirect para `/setup` com banco vazio.
- `INFRA_BYPASS_PATHS` — `/health`, `/readyz`, `/favicon.ico`: isentas de Host/HTTPS,
  para que health checks externos batam por IP.

### 3.3 Blueprints — `app/blueprints/`

- **`public.py`** — assets estáticos (logo SVG, CSS, scripts JS de ficha/foto/
  procedimentos), `/health` (liveness), `/readyz` (readiness com `SELECT 1`),
  `/favicon.ico`.
- **`auth.py`** — `/login` (GET/POST), `/setup` (GET/POST, loopback apenas),
  `/reauth` (GET/POST), `/logout` (POST). Login bem-sucedido cria uma sessão em
  estágio `mfa_pending` e redireciona ao segundo fator.
- **`mfa.py`** — `/mfa/setup` (GET/POST, cadastro do TOTP com QR e códigos de backup)
  e `/mfa` (GET/POST, verificação). Só acessível a sessões `mfa_pending`.
- **`operations.py`** — `/` (dashboard), `/patients*`, `/attendance` (GET/POST),
  `/records`, `/receipts/<id>.txt`, `/patients/<id>/history`,
  `/patients/<id>/frequency-sheet`, `/api/patients`, `/api/records`.
- **`admin.py`** — `/users` (GET/POST), `/users/update` (POST), `/audit` (GET).

O Flask serve **todas** as rotas; não há fallback WSGI legado.

### 3.4 Templates — `app/templates/`

Jinja com autoescape. `layout.html` é o shell (topbar, navegação restrita por
permissão, banners, caixa de auth); `_macros.html` reúne fragmentos reutilizáveis.
Páginas: `dashboard.html`, `patients/{list,form,history}.html`, `attendance.html`,
`records.html`, `users.html`, `audit.html`, `frequency_sheet.html`, `error.html`,
`auth/{login,setup,reauth}.html`.

### 3.5 Serviços de domínio — `app/services/`

Serviços reais presentes no código:

| Domínio | Serviços / módulos |
|---------|--------------------|
| Autenticação / sessão | `auth_service.py`, `auth_security.py`, `auth_common.py`, `auth_user_repository.py`, `auth_session_repository.py`, `auth_lockout_repository.py`, `auth_setup_token_service.py` |
| Pacientes | `patient_service.py`, `patient_repository.py`, `patient_lookup_index.py`, `patient_storage_migrator.py` |
| Presença | `attendance_service.py`, `attendance_repository.py`, `attendance_receipts.py` |
| Auditoria | `audit_service.py`, `audit_integrity.py`, `audit_repository.py`, `audit_sanitizer.py` |
| Biometria | `biometric.py` (`MockBiometricProvider`; guard contra mock em produção) |
| Proteção de dados | `data_protection.py` (DPAPI), `data_protection_envelope.py` (envelope de software AES-GCM / v1 legado) |
| Segundo fator | `two_factor.py` (TOTP RFC 6238 + códigos de backup), `auth_mfa_repository.py` (persistência, segredo cifrado em repouso) |
| Outros | `rate_limiter.py`, `unit_repository.py`, `frequency_sheet_service.py` |

> **Nota sobre MFA:** o segundo fator (TOTP) é **obrigatório para todos os papéis** e
> está integrado ao fluxo real de login. As primitivas vêm de `two_factor.py` (via
> `pyotp`/`qrcode`); a persistência fica em `auth_mfa_repository.py` (segredo cifrado
> em repouso com `DataProtector`, códigos de backup como PBKDF2-SHA256 com salt e 100.000 iterações, de uso único; leitura de SHA-256 legado);
> as rotas `/mfa/setup` (cadastro com QR) e `/mfa` (verificação) vivem no blueprint
> `app/blueprints/mfa.py`. Ver seção 6 (Modelo de segurança) para o fluxo de estados.

### 3.6 Persistência — `app/database.py`

PostgreSQL via **psycopg 3** com `psycopg_pool.ConnectionPool` (`min_size=0`,
`max_size` configurável por `APP_DB_POOL_MAX_SIZE`, padrão 10). Conexões transacionais
com `SET LOCAL search_path`. O schema é criado por `init_database()` (idempotente, com
`ALTER TABLE ... ADD COLUMN IF NOT EXISTS` para migrações in-place). Tabelas principais:
`patients`, `attendance_records`, `radiotherapy_procedures`,
`patient_radiotherapy_procedures`, `users`, `sessions`, `audit_logs`,
`audit_chain_state`, `audit_runtime_state`, `login_throttles`, `setup_tokens`, `units`,
`user_mfa`. O campo `last_totp_step` impede a reutilização do mesmo passo
de 30 segundos. O reset administrativo em `POST /users/reset-mfa` revoga
as sessões do titular na mesma transação. A confirmação do segundo fator e a
reautenticação renovam o cookie de sessão e o token CSRF. Com
`APP_FORCE_COOKIE_SECURE=true`, os cookies têm prefixo `__Host-`.

Triggers PL/pgSQL (`increment_audit_chain_revision`) incrementam uma revisão a cada
INSERT/UPDATE/DELETE em `audit_logs`, dando suporte à detecção de adulteração.

A aplicação usa a conexão de `PRESENCA_DATABASE_URL` e o schema `public`.
Em testes, cada execução usa um **schema isolado** derivado do hash do caminho
(`pc_<sha256[:24]>`) sobre `APP_TEST_DATABASE_URL`, criado e dropado por teste (sem
mocking, contra PostgreSQL real).

## 4. Inicialização explícita do runtime

Construtores de serviço recebem dependências mas **não criam arquivos/tabelas**. A
inicialização só ocorre em `PresencaClinicaWebApp.initialize_runtime()`, na ordem:

1. `auth_service.initialize_runtime()`
2. `patient_service.initialize_runtime()`
3. `attendance_service.initialize_runtime()`
4. `audit_service.initialize_runtime()`
5. `audit_service.require_runtime_secret_compatible()` — verifica que o segredo da
   trilha é compatível antes de aceitar requisições.

A ordem importa: autenticação e dados precisam existir antes da verificação final da
cadeia de auditoria. Isso mantém os testes isolados e o bootstrap previsível.

## 5. Fluxo de requisição e de dados

### 5.1 Fluxo de requisição

```mermaid
flowchart TD
    Client[Cliente HTTP] --> Waitress[Waitress WSGI - app/web.py]
    Waitress --> WSGI["PresencaClinicaWebApp.__call__ delega"]
    WSGI --> Flask[Flask app interno - factory.py]

    Flask --> Before[before_request]
    Before --> ReqId[Gera request_id + marca inicio]
    ReqId --> Host{Host valido? C-03}
    Host -- nao --> Err400[400 error.html]
    Host -- sim --> Https{HTTPS exigido e seguro?}
    Https -- redirect --> R303[303 to_https_url]
    Https -- ok --> Rate{Rate limit OK?}
    Rate -- nao --> R429[429 Too Many Requests]
    Rate -- sim --> Session[Carrega g.auth_session]
    Session --> Guard{Setup / Login guard}
    Guard -- sem usuarios --> Setup[Redirect /setup]
    Guard -- anonimo em rota privada --> Login[Redirect /login]
    Guard -- ok --> Route[Blueprint resolve a rota]

    Route --> Perm[_require_permission RBAC]
    Perm --> CSRF[_require_csrf_from_form se POST]
    CSRF --> Reauth[_require_recent_reauth_or_redirect se sensivel]
    Reauth --> Services[Servicos de dominio]
    Services --> Render[render_template Jinja]
    Render --> After[after_request]
    After --> Headers[Cabecalhos de seguranca + X-Request-Id + access log]
    Headers --> Client
```

### 5.2 Fluxo de dados (persistência e cifragem)

```mermaid
flowchart LR
    BP[Blueprint] --> Svc[Service de dominio]
    Svc --> DP[DataProtector]
    DP -- Windows --> DPAPI[DPAPI CryptProtectData]
    DP -- nao-Windows --> Env[Envelope AES-256-GCM]
    Svc --> Idx[PatientLookupIndex - blind index HMAC]
    Svc --> Repo[Repository psycopg 3]
    Repo --> Pool[ConnectionPool]
    Pool --> PG[(PostgreSQL)]
    Idx -. document_id_lookup / medical_record_lookup / trigramas .-> PG
    Svc --> Receipts[Comprovantes .txt cifrados em exports/]
    Audit[AuditService] --> Chain[event_hash HMAC encadeado prev_hash]
    Chain --> PG
```

## 6. Modelo de segurança

### 6.1 RBAC (papéis e permissões) — `app/services/auth_common.py`

Três papéis com conjuntos de permissões fixos:

| Papel | Permissões |
|-------|-----------|
| `admin` | `dashboard:view`, `patients:view`, `patients:edit`, `attendance:create`, `records:view`, `receipts:view`, `api:read`, `users:manage`, `audit:view` |
| `recepcao` | `dashboard:view`, `patients:view`, `patients:edit`, `attendance:create`, `records:view`, `receipts:view` |
| `auditoria` | `dashboard:view`, `patients:view`, `records:view`, `receipts:view`, `audit:view` |

**Controle horizontal por unidade (A-08):** `can_access_patient(user, patient_unit_id)`
— admin tem visão global; recepção/auditoria sem unidade veem somente pacientes
sem unidade; com unidade veem apenas a própria unidade.

### 6.2 Sessão e CSRF

- Cookie de sessão `presenca_clinica_session`: `HttpOnly`, `SameSite=Strict`, `Path=/`,
  `Secure` quando a requisição é segura **ou** `APP_FORCE_COOKIE_SECURE` está ligado
  (M-06; o padrão acompanha `APP_REQUIRE_HTTPS`).
- **Dois timeouts**: ocioso (`SESSION_IDLE_MINUTES`, padrão 15 min, renovado a cada
  requisição) e absoluto (`SESSION_ABSOLUTE_MINUTES`, padrão 4 h, teto rígido).
- **CSRF por sessão** (não por formulário), regenerado no login; `POST /logout`
  também exige CSRF válido.
- **CSRF anônimo do `/login` (A-04)**: par cookie+formulário separado
  (`presenca_clinica_login_csrf`), assinado por HMAC e validado em
  `web_security.validate_login_csrf`.

### 6.3 Reautenticação por escopo (A-05)

Ações sensíveis chamam `_require_recent_reauth_or_redirect(next_path, scope, target_id)`,
que redireciona para `/reauth` quando não há reauth recente. A reauth cria uma janela
temporária (`REAUTH_WINDOW_MINUTES`, padrão 10 min) **bindada a um alvo**
(`reauth_target_id`) quando aplicável — ex.: remoção de paciente e comprovantes são
ligados ao id concreto. O motivo é armazenado como **hash** (`reauth_reason_hash`),
nunca em claro. Escopos em uso: `users:manage`, `audit:view`, `receipts:view`,
`patients:remove`. A reauth de remoção é **uso único** (queimada após o sucesso via
`clear_session_reauthentication`).

### 6.4 Lockout de login e rate limiting

- **Lockout de credenciais**: contagem de falhas por usuário e por origem em janela
  configurável (`LOGIN_FAILURE_*`, `LOGIN_LOCKOUT_MINUTES`), persistida em
  `login_throttles`. Login/reauth com falhas excessivas retornam `429`.
- **Rate limiting em memória** (`InMemoryRateLimiter`): roda no `before_request`, por
  origem e por sessão, mais estrito para escritas (`RATE_LIMIT_*`). É **somente em
  memória** — reinício zera os contadores.

### 6.5 Criptografia em repouso

A cifra fica **ligada por padrão em todas as plataformas**
(`APP_ENCRYPT_DATA_AT_REST=true`); o backend é escolhido por
`APP_ENCRYPTION_BACKEND` (`auto` | `dpapi` | `software`). A **escrita** usa o
backend ativo; a **leitura** decide pelo marcador gravado no próprio valor —
trocar de backend não quebra o acervo, e os migradores de boot recifram tudo
para o backend ativo (`normalize_*`). Em produção o servidor web exige a cifra ativa e recusa a exceção de texto em claro.

- **Backend `dpapi`** (Windows): texto cifrado tem marcador
  `enc:v2:dpapi:<scope>:<base64>`. Entropia derivada de
  `SHA-256(context_label|purpose|secret_key)`. Suporta escopos `user`/`machine`
  e contextos legados na leitura. **Prende os dados à máquina/conta de origem**
  — dumps não são restauráveis em outra máquina.
- **Backend `software`** (qualquer plataforma; automático fora do Windows):
  texto cifrado tem marcador `enc:v2:sw:<scope>:<base64>`, envolvendo um blob
  **`soft:v2` = AES-256-GCM** com nonce de 96 bits e AAD de contexto
  (`context_label|purpose|scope`); chave AES derivada de `APP_SECRET_KEY` por
  SHA-256 + HMAC. Portável: qualquer máquina com a mesma chave decifra — é o
  backend recomendado para produção e backups restauráveis. A
  versão legada `soft:v1` (XOR-keystream + tag HMAC-SHA256, *encrypt-then-MAC*)
  é mantida apenas para **descriptografar** blobs antigos.
- PII tratada como cifrada em repouso: `full_name`, `document_id`, prontuário, foto,
  templates biométricos. **Comprovantes `.txt`** ficam cifrados em `exports/` e são
  decifrados sob demanda em `GET /receipts/<id>.txt` (exige `receipts:view` + reauth).

Tanto `DataProtector`, `AuditIntegrityService` quanto `PatientLookupIndex` **recusam
operar sem `APP_SECRET_KEY` não-vazia** (C-04): sem o segredo da instalação, hashes da
cadeia e índices cegos seriam previsíveis. Em dev, um segredo local é persistido em
`data/app_secret.key`; em produção, `APP_SECRET_KEY` é obrigatória.

### 6.6 Busca por índice cego (blind index) — `patient_lookup_index.py`

A busca por **CPF/documento** e **prontuário/laudo** nunca usa texto em claro: usa
hashes determinísticos HMAC-SHA256 (`document_id_lookup`, `medical_record_lookup`),
com índices `UNIQUE` parciais no PostgreSQL. A busca por **nome** usa **trigramas
cegos** (HMAC-SHA256 truncado) armazenados em `full_name_trigrams` e consultados por
containment via índice **GIN** (M-03) — o nome em claro permanece cifrado e o índice
`LOWER(full_name)` foi removido (M-11) por ser inútil sobre ciphertext.

### 6.7 Trilha de auditoria com hash encadeado — `audit_integrity.py`

Cada evento recebe um `event_hash = HMAC-SHA256(secret_key, payload | prev_hash)`,
encadeando os registros (`prev_hash`). `verify_chain()` recomputa e compara em tempo
constante (`hmac.compare_digest`), detectando qualquer adulteração. A origem é
registrada como `source_hash` (HMAC truncado), nunca o IP em claro. Metadados passam
por `AuditMetadataSanitizer` para nunca registrar PII/credenciais.

### 6.8 Cabeçalhos de segurança — `web_security.security_headers`

Aplicados por `setdefault` no `after_request`: `Cache-Control: no-store`, `Pragma`,
`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy:
no-referrer`, `Permissions-Policy` (geolocation/camera/microphone restritos), uma
**CSP** restritiva (`default-src 'self'`, `object-src 'none'`, `frame-ancestors
'none'`, `form-action 'self'` etc.) e, em requisições seguras, **HSTS**
(`max-age=31536000; includeSubDomains`). A rota do formulário de paciente libera
`camera=(self)` pontualmente para a captura por webcam.

### 6.9 Validação de Host e HTTPS (C-03)

Com `APP_PUBLIC_BASE_URL` configurada, o Host da requisição é validado contra a
allowlist (`host_matches_public_base_url`), exceto loopback e rotas de infraestrutura.
O redirect HTTPS (`to_https_url`) **não confia no header Host** quando há
`APP_PUBLIC_BASE_URL` — usa a base canônica. Cabeçalhos de proxy
(`X-Forwarded-For`/`-Proto`) só são considerados quando `APP_TRUST_PROXY_HEADERS=true`
e o `REMOTE_ADDR` está em `APP_TRUSTED_PROXY_CIDRS`.

## 7. Inventário de endpoints

Extraído diretamente dos blueprints. Permissões e reauth indicam as guardas aplicadas
na rota.

| Método | Rota | Blueprint | Permissão | Reauth (escopo) |
|--------|------|-----------|-----------|------------------|
| GET | `/health` | public | — (público) | — |
| GET | `/readyz` | public | — (público) | — |
| GET | `/favicon.ico` | public | — (público) | — |
| GET | (logo, CSS, scripts de assets) | public | — (público) | — |
| GET/POST | `/login` | auth | — (anônimo, CSRF anônimo A-04) | — |
| GET/POST | `/setup` | auth | — (loopback apenas, uso único) | — |
| GET/POST | `/mfa/setup` | mfa | sessão `mfa_pending` (CSRF) | cadastro do 2º fator |
| GET/POST | `/mfa` | mfa | sessão `mfa_pending` (CSRF) | verificação do 2º fator |
| GET/POST | `/reauth` | auth | sessão ativa | — |
| POST | `/logout` | auth | sessão ativa (CSRF) | — |
| GET | `/` (dashboard) | operations | `dashboard:view` | — |
| GET | `/patients` | operations | `patients:view` | — |
| GET/POST | `/patients/new` | operations | `patients:edit` | — |
| POST | `/patients/search` | operations | `patients:view` | — |
| POST | `/patients/remove` | operations | `patients:edit` | `patients:remove` (bind ao id, uso único) |
| GET | `/patients/<id>/history` | operations | `patients:view` + `records:view` | — |
| GET | `/patients/<id>/frequency-sheet` | operations | `patients:view` + `records:view` | — |
| GET/POST | `/attendance` | operations | `attendance:create` | — |
| GET | `/records` | operations | `records:view` | — |
| GET | `/receipts/<id>.txt` | operations | `receipts:view` | `receipts:view` (bind ao id) |
| GET | `/api/patients` | operations | `api:read` + `patients:view` | — |
| GET | `/api/records` | operations | `api:read` + `records:view` | — |
| GET/POST | `/users` | admin | `users:manage` | `users:manage` |
| POST | `/users/update` | admin | `users:manage` | `users:manage` |
| GET | `/audit` | admin | `audit:view` | `audit:view` |

> O preview de comprovante em `/attendance` e `/records` também respeita a reauth de
> escopo `receipts:view` para exibir o texto integral; sem reauth, mostra apenas um
> aviso protegido.

## 8. Limitações conhecidas e trabalho futuro

- **Sessões/lockout em PostgreSQL, mas rate limiter em memória**: o
  `InMemoryRateLimiter` não persiste entre reinícios nem entre instâncias. Para
  produção multi-instância, considerar limitador externo.
- **Biometria simulada**: `MockBiometricProvider`. Hardware real = subclasse de
  `BiometricProvider` injetada no `PatientService`. Em produção, há guard que recusa
  subir com o mock ou com `APP_ALLOW_MOCK_BIOMETRICS=true`.
- **Recuperação de MFA**: o segundo fator (TOTP) é obrigatório e integrado ao login.
  A recuperação em caso de perda do dispositivo + códigos de backup é um **ato
  administrativo** — `POST /users/reset-mfa` (admin + reauth) zera o `user_mfa` e força
  novo cadastro. Não há autosserviço de reset **por design** (seria um bypass do MFA).
  Falta apenas, como evolução, integrar o 2º fator a um IdP/SSO corporativo, se exigido.
- **HTTPS não exigido em dev**: em produção, definir `APP_REQUIRE_HTTPS=true` +
  `APP_PUBLIC_BASE_URL`; TLS é terminado em proxy/IIS/nginx (o runtime Waitress não
  serve TLS diretamente).
- **Backup/restore**: dump e restauração validada via scripts PowerShell em `scripts/`
  (o dump exclui a chave de criptografia e `exports/` — fazer backup desses
  separadamente).
