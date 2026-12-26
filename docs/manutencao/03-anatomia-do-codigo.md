# 03 — Anatomia do código

**Camada 2.** Este é o mapa. Para cada módulo: **o que faz**, **como se usa** e **do
que depende**. Use-o como referência — não precisa ler de ponta a ponta.

Medição de 08/09/2026: **11.608 linhas físicas** em **46 módulos**
Python sob `app/`. Os testes e as métricas atuais estão em
[qualidade e testes](../qualidade-e-testes.md); contagem estática não comprova execução.

---

## 1. A pilha, de cima para baixo

```
main.py
   └── app/web.py            PresencaClinicaWebApp  (adaptador WSGI + dono dos serviços)
          └── app/factory.py create_flask_app       (hooks, error handlers, blueprints)
                 └── app/blueprints/*.py            (rotas)
                        ├── app/templates/**        (Jinja)
                        ├── app/web_*.py            (helpers de requisição/resposta)
                        └── app/services/*.py       (regra de negócio)
                               └── app/services/*_repository.py
                                      └── app/database.py  (pool psycopg)
```

**Regra de dependência:** as setas apontam só para baixo. Um serviço nunca importa um
blueprint; um repositório nunca importa um serviço. Se você precisar quebrar isso,
provavelmente a responsabilidade está no lugar errado.

---

## 2. Entrada e ciclo de vida

### `main.py`

Três linhas: chama `app.web.run_from_environment()`. Existe para dar um ponto de
entrada óbvio.

### `app/web.py` — `PresencaClinicaWebApp`

**O que faz.** É o **dono dos serviços** e um adaptador WSGI fino. Constrói
`AuthService`, `PatientService`, `AttendanceService`, `AuditService`, o provider
biométrico e o rate limiter, e delega toda requisição ao Flask interno.

**Como se usa.**

```python
app = PresencaClinicaWebApp(...)
app.initialize_runtime()      # cria tabelas, roda migradores — ver seção 3
app(environ, start_response)  # delega para self._flask_app.wsgi_app
```

Também expõe `run_server()` (sobe o Waitress) e `run_from_environment()`.

**Do que depende.** De tudo em `app/services/` e de `app/factory.py`.

> As referências a `legacy_app` e `LEGACY_APP` apontam para o adaptador
> `PresencaClinicaWebApp`. O teste `tests/test_architecture.py` verifica
> que ele não herda mixins.

**Método que você vai usar muito:** `app._audit(...)` — atalho para registrar evento na
trilha de auditoria a partir de um blueprint.

### `app/factory.py` — `create_flask_app`

**O que faz.** Monta o Flask e liga toda a proteção transversal. É o arquivo mais
importante do sistema para entender segurança, porque é onde as guardas rodam **antes
de qualquer rota**.

Registra, nesta ordem:

| Gancho | Responsabilidade |
|---|---|
| `before_request` | `request_id` → Host (C-03) → HTTPS → rate limit → carregar sessão → guardas de setup/login/MFA |
| `after_request` | Cabeçalhos de segurança (`setdefault`), `X-Request-Id`, access log |
| `errorhandler` 400/403/404/500 | Renderiza `error.html` com status em Title Case |
| `context_processor` | Injeta `auth_session`, `role_label`, flags `can_*` em todo template |
| Jinja globals | Constantes de marca e rotas de asset |

Define também quatro conjuntos de caminhos que você **precisa** conhecer ao criar rota:

- `PUBLIC_FLASK_PATHS` — não exigem sessão autenticada
- `MFA_FLASK_PATHS` — alcançáveis por sessão `mfa_pending`
- `SETUP_BYPASS_PATHS` — não redirecionam para `/setup` quando o banco está vazio
- `INFRA_BYPASS_PATHS` — isentos de validação de Host e HTTPS (`/health`, `/readyz`)

**Como se usa.** Você raramente edita `factory.py`. Edita quando: cria rota pública,
adiciona flag de permissão ao shell, ou registra blueprint novo.

**Do que depende.** De `web_security`, `logging_config`, `web_common` e dos cinco
blueprints (importados **dentro** da função, de propósito, para manter a factory
testável e evitar import circular).

---

## 3. Inicialização explícita do runtime

Este é um padrão deliberado e você precisa entendê-lo antes de escrever teste.

**Construtores de serviço não criam nada.** Nem tabela, nem arquivo, nem diretório.
Eles só guardam dependências. Toda a criação acontece em um único lugar:
`PresencaClinicaWebApp.initialize_runtime()`, na ordem:

1. `auth` — tabelas de usuário, sessão, MFA, lockout, setup token
2. `patients` — tabela de pacientes, procedimentos, migradores de armazenamento
3. `attendance` — tabela de presença
4. `audit` — trilha, estado da cadeia, triggers
5. Checagem de compatibilidade do segredo da auditoria

**Por que isso importa para você:** um teste pode construir serviços sem tocar no
banco. E a ordem de bootstrap é previsível — se você adicionar um serviço que precisa
de tabela, adicione a inicialização aqui, não no `__init__`.

---

## 4. Blueprints — as rotas

Todos em `app/blueprints/`. Escolha o blueprint pelo domínio.

### `public.py`

Assets estáticos e sondas. Serve logo, CSS (`web_view_styles.WEB_APP_CSS`), os scripts
de foto/ficha/procedimentos, `/favicon.ico`, e as duas sondas:

- **`/health`** — *liveness*. Raso, sempre `{"status":"ok"}`. Responde mesmo com o
  banco fora.
- **`/readyz`** — *readiness*. Executa `SELECT 1` no PostgreSQL; 200 `{"status":"ready"}`
  ou 503 `{"status":"unavailable"}`. Reporta também `checks.biometric_reader`
  (`ok`/`indisponivel`/`nao-suportado`) — que **não** altera o código HTTP, de propósito.

A distinção é intencional: um orquestrador que confunde as duas reinicia a aplicação
sempre que o banco pisca.

### `auth.py`

`/login` (GET e POST), `/setup`, `/reauth`, `/logout`.

`/setup` é o bootstrap do primeiro admin, **restrito a loopback** e desligável por
`APP_SETUP_ENABLED` (padrão: desligado em produção).

### `mfa.py`

`/mfa` (verificar código) e `/mfa/setup` (matrícula TOTP). São as **únicas** rotas
alcançáveis por uma sessão `mfa_pending`, além de `/logout` e dos assets.

### `operations.py` — o maior (1.017 linhas)

O sistema em si: dashboard, CRUD de pacientes, busca, presença, registros,
comprovantes, folha de frequência e as rotas `/api/*`.

> É o arquivo mais próximo do limite de tamanho saudável. Se for acrescentar um
> domínio novo e grande, considere um blueprint próprio em vez de engordá-lo.

### `admin.py`

`/users`, `/users/update`, `/users/reset-mfa`, `/audit`.

`POST /users/reset-mfa` limpa a linha de `user_mfa` do usuário e força nova matrícula.
Exige admin **e** reautenticação. **Não existe auto-reset por design** — seria um
desvio do segundo fator.

---

## 5. Templates

Em `app/templates/`:

| Arquivo | Papel |
|---|---|
| `layout.html` | A casca: topo, navegação filtrada por permissão, banners, caixa de sessão |
| `_macros.html` | Fragmentos reutilizáveis: `page_header`, `metric`, `page_stat`, `text_input`, `textarea`, `pagination`, `role_options` |
| `error.html` | Página de erro; força o shell deslogado passando `auth_session=None` |
| `dashboard.html`, `records.html`, `attendance.html`, `users.html`, `audit.html`, `frequency_sheet.html` | Páginas |
| `patients/{list,form,history}.html` | Pacientes |
| `auth/{login,setup,reauth,mfa_setup,mfa_verify}.html` | Autenticação |

**Ao criar página nova:** estenda `layout.html` e reuse `_macros.html`. Não escreva
`<input>` cru se já existe a macro `text_input`.

---

## 6. Helpers da camada web

Quatro módulos concretos. **Não são mixins e não devem virar.**

### `app/web_security.py` — o mais importante

**O que faz.** Tudo que envolve ler a requisição com desconfiança: cookies, CSRF,
origem do cliente, proxy, Host, HTTPS, cabeçalhos de segurança, leitura de formulário.

Funções que você vai usar: `read_cookies`, `client_source`, `is_secure_request`,
`is_local_request`, `to_https_url`, `host_matches_public_base_url`,
`build_session_cookie`, `generate_anonymous_csrf_token`, `validate_login_csrf`,
`security_headers`, `read_form`, `require_form_fields`.

> **Este é o alvo de patch dos testes.** Como `config.py` lê o ambiente na importação
> (capítulo [02](02-stack-e-porques.md) §11), os testes fazem patch do atributo do
> módulo — `app.web_security.APP_REQUIRE_HTTPS`, `APP_PUBLIC_BASE_URL`,
> `APP_TRUST_PROXY_HEADERS`. O `__all__` do módulo é a lista do que pode ser patchado.

### `app/web_support.py`

Apresentação e serialização: `role_label`, `unit_label`, `mask_document`, `mask_phone`,
`page_from_query`, `patient_to_dict`, `record_to_dict`, `viewer_unit_id`,
`resolve_patient_unit_kwargs`.

`viewer_unit_id` é o ponto onde o controle horizontal de unidade (A-08) vira parâmetro
de consulta. Ver capítulo [04](04-seguranca.md).

### `app/web_render.py`

`html_response`, `redirect_response`, `error_response`. Existem por um motivo único e
específico: **forçar o reason-phrase HTTP em Title Case**, porque o Werkzeug o
normaliza para MAIÚSCULAS e os testes congelam `"303 See Other"`. Use estes helpers em
vez de montar `Response` à mão.

### `app/web_common.py` e `app/web_view_styles.py`

Constantes de rota/asset, e o CSS da aplicação como string.

---

## 7. Serviços de domínio

### Módulos de autenticação

`auth_service.py` é a **fachada**; os demais são componentes focados que ele compõe.

| Módulo | Responsabilidade |
|---|---|
| `auth_service.py` | Fachada: login, sessão, permissões, MFA, reauth |
| `auth_common.py` | Papéis, `ROLE_PERMISSIONS`, estágios de sessão, `can_access_patient`, helpers de timestamp |
| `auth_security.py` | Primitivas: PBKDF2 de senha (600 mil iterações), tokens, assinatura HMAC |
| `auth_user_repository.py` | CRUD de usuário |
| `auth_session_repository.py` | Ciclo de vida da sessão, timeouts, campos de reauth |
| `auth_lockout_repository.py` | Contagem de falhas e bloqueio de login |
| `auth_mfa_repository.py` | Estado do TOTP por usuário (`user_mfa`) |
| `auth_setup_token_service.py` | Desafio curto do bootstrap local |

**`auth_common.py` é onde vive a matriz de permissões.** Três papéis — `admin`,
`recepcao`, `auditoria` — e um conjunto de permissões cada. Adicionar permissão é
editar `ROLE_PERMISSIONS`; ver a receita no capítulo [06](06-receitas-de-manutencao.md).

### Pacientes — quatro módulos

| Módulo | Responsabilidade |
|---|---|
| `patient_service.py` | Casos de uso: cadastrar, atualizar, buscar, anonimizar |
| `patient_repository.py` | SQL (854 linhas — o maior repositório), com a cifra isolada dos casos de uso |
| `patient_lookup_index.py` | Índices cegos: CPF, prontuário, trigramas de nome |
| `patient_storage_migrator.py` | Normaliza/reencripta armazenamento no boot |

### Presença — três módulos

`attendance_service.py` (casos de uso), `attendance_repository.py` (SQL),
`attendance_receipts.py` (arquivo de comprovantes, **cifrados em repouso** em
`exports/`).

`frequency_sheet_service.py` consolida a ficha de frequência individual para impressão.

### Auditoria — quatro módulos

| Módulo | Responsabilidade |
|---|---|
| `audit_service.py` | API de registro de evento e `verify_chain()` |
| `audit_integrity.py` | Cálculo de `event_hash` e verificação encadeada |
| `audit_repository.py` | Persistência |
| `audit_sanitizer.py` | **Remove PII dos metadados antes de gravar** |

`audit_sanitizer.AuditMetadataSanitizer` é obrigatório: nunca grave metadado de
auditoria sem passar por ele.

---

## 8. Segurança e infraestrutura transversal

### `data_protection.py` — `DataProtector`

**O que faz.** Cifra e decifra valores em repouso. Escreve com o backend ativo; **lê
despachando pelo marcador do próprio valor** (`enc:v2:dpapi:` ou `enc:v2:sw:`).

**Do que depende.** De `ctypes` (DPAPI, só Windows) e de `data_protection_envelope`
(AES-GCM, qualquer plataforma).

> O módulo tem um bloco de import condicional por plataforma no topo (`windll`). Ele
> tem uma pegadinha de verificação de tipos — ver capítulo
> [08](08-depuracao-e-armadilhas.md).

### `data_protection_envelope.py`

Envelope de software. **v2 = AES-256-GCM** (use este). **v1 = XOR+HMAC legado**
(apenas leitura de blobs antigos).

O contexto (`context_label|purpose|scope`) entra como **AAD**, então um blob cifrado
para um propósito não pode ser reaproveitado em outro.

### `rate_limiter.py` — `InMemoryRateLimiter`

Limite por origem e por sessão, mais restrito para escrita. **Em memória**: reiniciar
o processo zera os contadores, e múltiplas instâncias não compartilham estado. Está
registrado como limitação conhecida.

### `two_factor.py`

TOTP via `pyotp`, QR em SVG via `qrcode`, e os códigos de backup. Os códigos são
guardados com **hash PBKDF2 salgado** e comparados em tempo constante.

### `biometric.py`

Define o `Protocol` `BiometricProvider` (`enroll`, `verify`, `provider_name`), a
implementação simulada `MockBiometricProvider`, e funções que são o ponto de
integração do hardware real:

- `resolve_biometric_provider(spec)` — instancia a classe apontada por
  `APP_BIOMETRIC_PROVIDER="modulo:Classe"`, **validando o contrato antes de usar**:
  atributos presentes, construtor sem argumentos, assinaturas de `enroll`/`verify`
  compatíveis e `provider_name` não vazio. Falhar no boot com mensagem clara é melhor
  que um `TypeError` no meio de um cadastro.
- `ensure_biometric_provider_allowed(...)` — controla o uso do simulador no serviço.
  O servidor web também recusa `APP_ALLOW_MOCK_BIOMETRICS=true` em produção.
- `probe_biometric_provider(provider)` — sonda o leitor pelo método **opcional**
  `self_test()`, devolvendo `("ok" | "indisponivel" | "nao-suportado", detalhe)`. Nunca
  propaga exceção — é usada por `/readyz`.
- `BiometricDeviceUnavailableError` — subclasse de `ValueError` levantada quando o
  conector marca `device_available=False`, para distinguir **leitor quebrado** de
  **dedo errado** na mensagem ao operador.

Contrato completo para o fornecedor:
[`docs/integracao-biometrica.md`](../integracao-biometrica.md). Para verificar um
conector de terceiro: `python scripts/verificar_provider.py <modulo>:<Classe>`.

### `logging_config.py`

JSON de uma linha em produção, legível fora dela. Loggers sob `presenca_clinica.*`. Cada
requisição ganha `request_id` propagado por `ContextVar` e devolvido no cabeçalho
`X-Request-Id`.

---

## 9. Persistência

### `app/database.py`

O núcleo. Contém:

- **Pool** por URL (`_pool_for`), com `row_factory=dict_row`
- **`get_connection()`** — contexto transacional; aceita `write_lock=True` para pegar
  `pg_advisory_xact_lock`
- **`init_database()`** — aplica o schema, popula procedimentos, garante linhas de
  runtime e cria os triggers de auditoria
- **`_schema_statements()`** — a lista de comandos DDL idempotentes (ver capítulo
  [05](05-dados-e-persistencia.md))
- **Isolamento de teste** — `_resolve_target` decide entre banco de runtime (schema
  `public`) e banco de teste (schema derivado por hash do caminho)
- **`check_database_available()`** — sondagem barata do `/readyz`
- Os proxies de compatibilidade `ConnectionProxy` e `CursorProxy`

### Repositórios

`patient_repository.py`, `attendance_repository.py`, `audit_repository.py`,
`auth_*_repository.py`, `unit_repository.py`.

**Convenção:** todo SQL vive em repositório. Se você escrever `SELECT` dentro de um
blueprint ou de um serviço, está no lugar errado.

---

## 10. Utilitários

- **`app/formatting.py`** — datas em pt-BR (`format_datetime_pt_br`,
  `normalize_birth_date_input`).
- **`app/models.py`** — as dataclasses de domínio.
- **`app/config.py`** — toda a configuração, lida uma vez na importação.

---

## 11. Mapa rápido: "quero mexer em X, onde fica?"

| Quero mexer em… | Vá para |
|---|---|
| Uma tela | `app/templates/` + a rota em `app/blueprints/` |
| Uma regra de negócio | `app/services/<dominio>_service.py` |
| Uma consulta SQL | `app/services/<dominio>_repository.py` |
| O schema do banco | `app/database.py::_schema_statements` |
| Quem pode fazer o quê | `app/services/auth_common.py::ROLE_PERMISSIONS` |
| Um limite ou timeout | `app/config.py` |
| Cabeçalhos de segurança | `app/web_security.py::security_headers` |
| Guardas que rodam antes de toda rota | `app/factory.py::_before_request` |
| Cifra em repouso | `app/services/data_protection.py` |
| Integração do leitor biométrico | Instalar captura/conector e definir `APP_BIOMETRIC_PROVIDER`; ver [configurar leitor](../configurar-leitor.md) |
| Aparência (CSS) | `app/web_view_styles.py` |

---

**Próximo:** [04 — Segurança](04-seguranca.md), onde cada mecanismo é explicado pelo
ataque que ele impede.
