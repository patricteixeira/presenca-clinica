# 04 — Segurança

**Camada 2.** Cada mecanismo aqui é explicado por **três coisas**: o ataque concreto
que ele impede, onde ele mora no código, e o que quebra se você mexer nele.

Leia este capítulo **antes** de tocar em qualquer coisa relacionada a login, sessão,
permissão ou dado de paciente. Boa parte do que parece paranoia excessiva é a correção
de uma falha que já foi encontrada — os códigos `A-`, `C-` e `M-` nos comentários são
os identificadores dessas auditorias.

---

## 1. Onde a segurança acontece

A maior parte não está nas rotas. Está no **`before_request`** de `app/factory.py`, que
roda antes de qualquer rota, nesta ordem:

```
request_id → Host (C-03) → HTTPS → rate limit → carregar sessão → setup/login/MFA
```

**Consequência prática:** uma rota nova nasce protegida. Você não precisa lembrar de
checar sessão — o `before_request` já redirecionou para `/login` se não houvesse.

O que a rota **ainda precisa** fazer explicitamente:

1. `_require_permission(...)` — a permissão específica
2. `_require_csrf_from_form(...)` — em qualquer POST
3. `_require_recent_reauth_or_redirect(...)` — em ação sensível

---

## 2. RBAC vertical — quem pode fazer o quê

**Onde:** `app/services/auth_common.py::ROLE_PERMISSIONS`.

Três papéis, com permissões declaradas explicitamente:

| Permissão | `admin` | `recepcao` | `auditoria` |
|---|:--:|:--:|:--:|
| `dashboard:view` | ✓ | ✓ | ✓ |
| `patients:view` | ✓ | ✓ | ✓ |
| `patients:edit` | ✓ | ✓ | — |
| `attendance:create` | ✓ | ✓ | — |
| `records:view` | ✓ | ✓ | ✓ |
| `receipts:view` | ✓ | ✓ | ✓ |
| `api:read` | ✓ | — | — |
| `users:manage` | ✓ | — | — |
| `audit:view` | ✓ | — | ✓ |

O desenho é **allowlist**: um papel só tem o que está escrito. Não há herança entre
papéis, e isso é de propósito — herança faria "dar uma permissão à recepção" conceder
silenciosamente algo à auditoria.

As mesmas permissões alimentam o menu, via as flags `can_*` do `context_processor`.
Isso significa que **esconder o menu não é o controle** — o controle é o
`_require_permission` na rota. O menu é só cortesia.

---

## 3. RBAC horizontal — unidades de atendimento (A-08)

**Onde:** `app/services/auth_common.py::can_access_patient` e
`app/web_support.py::viewer_unit_id`.

O problema: dois papéis `recepcao` de unidades diferentes não deveriam ver os pacientes
um do outro. Papel sozinho não resolve — é o mesmo papel.

A regra implementada:

```python
if user.role == ROLE_ADMIN:      return True   # admin é irrestrito
return user.unit_id == patient_unit_id
```

### A falha que isso corrigiu

Antes, um não-admin **sem unidade atribuída** (`unit_id = None`) recebia acesso
irrestrito — o `None` era interpretado como "sem restrição". Era um bypass: bastava
criar um usuário e não atribuir unidade para ele enxergar tudo.

Hoje o inverso é verdade: não-admin sem unidade **não acessa paciente de unidade
alguma**, só o pool sem unidade.

### O sentinela `-1`

Você vai encontrar `UNASSIGNED_UNIT_SENTINEL = -1` e estranhar. A razão está no
comentário do código: ids do PostgreSQL começam em 1, então `-1` nunca corresponde a
uma unidade real. O filtro SQL `unit_id IS NOT DISTINCT FROM NULLIF(%s, -1)` com `%s = -1` reduz a
visão exatamente ao pool sem unidade — **sem precisar reescrever dezenas de assinaturas**
que recebem `viewer_unit_id: int | None`.

É uma gambiarra consciente e documentada. Se for refatorar, o alvo é substituir o
sentinela por um tipo de escopo explícito, não remover a checagem.

---

## 4. Sessão — dois relógios

**Onde:** `app/services/auth_session_repository.py`, configurado em `app/config.py`.

| Timeout | Padrão | Comportamento |
|---|---|---|
| **Ocioso** (`SESSION_IDLE_MINUTES`) | 15 min | Reinicia a cada requisição |
| **Absoluto** (`SESSION_ABSOLUTE_MINUTES`) | 4 h | Teto rígido; não reinicia |

Dois relógios porque cada um cobre um risco diferente. O ocioso protege o computador
de recepção deixado desbloqueado. O absoluto limita a janela de uso de um cookie
roubado, mesmo que o atacante mantenha a sessão "quente" com requisições periódicas.

O token de sessão é guardado no banco como **digest**, não em claro
(`sessions.token_digest`). Vazar o banco não entrega sessões utilizáveis.

### O cookie

Montado em `app/web_security.py::build_session_cookie`, sempre com:

- `HttpOnly` — JavaScript não lê
- `SameSite=Strict` — não viaja em requisição vinda de outro site
- `Secure` — quando a requisição é HTTPS **ou** quando `APP_FORCE_COOKIE_SECURE`

> **M-06:** `APP_FORCE_COOKIE_SECURE` existe porque um proxy mal configurado pode não
> repassar `X-Forwarded-Proto`, e nesse caso o cookie sairia sem `Secure` numa
> instalação HTTPS. O padrão acompanha `APP_REQUIRE_HTTPS`, então em produção
> HTTPS-only o cookie **sempre** sai com `Secure`.

---

## 5. CSRF — dois esquemas

### Sessão autenticada

Token **por sessão** (não por formulário), guardado em `sessions.csrf_token` e
regenerado no login. Todo POST valida — inclusive `POST /logout`.

> Por que `/logout` também: sem isso, um site hostil poderia deslogar o operador no
> meio do atendimento. É irritação, não roubo de dados, mas é gratuito impedir.

### Login anônimo (A-04)

Antes do login não existe sessão, logo não existe token de sessão. A solução é um par
**cookie + campo de formulário**:

- `GET /login` emite um token `nonce.assinatura` — o cookie
  `presenca_clinica_login_csrf` (10 min) e o campo escondido recebem o **mesmo** valor
- `POST /login` exige que os dois batam (`hmac.compare_digest`) **e** que a assinatura
  HMAC do nonce confira

Assim, um atacante que não consegue ler o cookie da vítima não consegue forjar o POST.

Funções: `generate_anonymous_csrf_token` e `validate_login_csrf` em
`app/web_security.py`.

---

## 6. Reautenticação por escopo (A-05)

**O problema.** Um operador logado se afasta do balcão. Alguém usa a sessão aberta para
remover um paciente. A sessão é legítima — o RBAC não ajuda.

**A solução.** Ações sensíveis exigem digitar a senha de novo, e essa liberação é
**estreita em três dimensões**:

| Dimensão | Campo em `sessions` | Efeito |
|---|---|---|
| **Tempo** | `reauthenticated_until` | ~10 min (`REAUTH_WINDOW_MINUTES`) |
| **Escopo** | `reauth_scope` | Liberar remoção não libera ver comprovante |
| **Alvo** | `reauth_target_id` | Liberar para o paciente 42 não vale para o 43 |

O `reauth_target_id` é o mais importante e o menos óbvio. Sem ele, reautenticar para
remover um paciente liberaria remover **qualquer** paciente na janela. A regra depende da operação: `receipts:view` usa o ID do registro e
`patients:remove` usa o ID do paciente. `users:manage` e `audit:view` são globais
e usam `0`. Não decidir o alvo apenas por ser leitura ou escrita.

O motivo da reauth é guardado como **hash**, não em texto — a trilha registra que houve
justificativa sem expor o conteúdo.

### Uso único na remoção

A reautenticação para remover paciente é **queimada** após o uso bem-sucedido. Não dá
para remover dois pacientes com uma liberação só.

> **Não estenda a janela de reauth sem revisão de segurança.** É regra do projeto.

---

## 7. MFA obrigatório (TOTP)

**Onde:** `app/blueprints/mfa.py`, `app/services/two_factor.py`,
`app/services/auth_mfa_repository.py`, tabela `user_mfa`.

Segundo fator é **obrigatório para todos os papéis**, integrado ao login real.

### O estágio `mfa_pending`

Quando a senha confere, o login cria uma sessão com
`auth_stage = "mfa_pending"`. Essa sessão:

- **não libera as rotas de operação antes de concluir o segundo fator**
- só alcança `/mfa`, `/mfa/setup`, `/logout` e os assets públicos
- é promovida a `active` apenas depois de um TOTP ou código de backup válido

O guarda é `app/factory.py::_mfa_guard`. `/logout` fica acessível de propósito: quem
parou no segundo fator precisa conseguir sair e trocar de usuário num computador
compartilhado de recepção.

A proposta de matrícula é assinada para aquela sessão e vence em cinco
minutos. O cadastro e a verificação consomem apenas o passo TOTP corrente.
A ativação e a reautenticação trocam o cookie e o CSRF. Um estado de sessão
desconhecido encerra o acesso.

### Segredo e códigos de backup

- O segredo TOTP é **cifrado em repouso** (`user_mfa.secret_ciphertext`)
- Os códigos de backup são guardados com **hash PBKDF2 salgado** e comparados em tempo
  constante — antes eram SHA-256 simples, corrigido por ser hash rápido sem sal

### Reset

Só admin, em `POST /users/reset-mfa`, com reautenticação. Limpa a linha de `user_mfa`,
revoga as sessões e força nova matrícula.

> **Não existe auto-reset e isso é intencional.** Um "esqueci meu segundo fator" que o
> próprio usuário resolve é, na prática, um desvio do segundo fator.

---

## 8. Lockout de login e rate limiting

São dois mecanismos diferentes, num nível diferente.

### Lockout — persistente, por credencial

**Onde:** `app/services/auth_lockout_repository.py`, tabela `login_throttles`.

| Config | Padrão |
|---|---|
| `LOGIN_FAILURE_WINDOW_MINUTES` | 15 |
| `LOGIN_FAILURE_LIMIT_USERNAME` | 5 |
| `LOGIN_FAILURE_LIMIT_SOURCE` | 10 |
| `LOGIN_LOCKOUT_MINUTES` | 15 |

Conta falhas por **usuário** e por **origem**, separadamente. O limite por origem
impede que um atacante espalhe tentativas por muitos usuários para escapar do limite
por usuário. Sobrevive a reinício porque está no banco.

### Rate limit — em memória, por requisição

**Onde:** `app/services/rate_limiter.py`, aplicado no `before_request`.

| Config | Padrão |
|---|---|
| `RATE_LIMIT_WINDOW_SECONDS` | 60 |
| `RATE_LIMIT_SOURCE_REQUESTS` | 120 |
| `RATE_LIMIT_SESSION_REQUESTS` | 180 |
| `RATE_LIMIT_WRITE_SOURCE_REQUESTS` | 30 |
| `RATE_LIMIT_WRITE_SESSION_REQUESTS` | 60 |

Escrita tem limite mais apertado que leitura. Responde 429 com `Retry-After`.

> **Limitação conhecida:** é em memória. Reiniciar zera; múltiplas instâncias não
> compartilham. Para produção com mais de uma instância, isso precisa de um limitador
> externo. Consulte o [guia de implantação](../../DEPLOY.md).

---

## 9. Validação de Host e HTTPS (C-03)

### Host

Se `APP_PUBLIC_BASE_URL` estiver configurada, o `Host` da requisição precisa bater com
ela — caso contrário, 400.

**O ataque que isso impede:** *host header poisoning*. Sem a checagem, um atacante
manda `Host: site-malicioso.invalid` e qualquer URL que o sistema montar a partir do `Host`
(um link em e-mail, um redirect) apontaria para o domínio dele.

Por isso `to_https_url` **prefere `APP_PUBLIC_BASE_URL`** e só cai no `Host` quando não
há base configurada (modo desenvolvimento).

`/health`, `/readyz` e `/favicon.ico` são isentos (`INFRA_BYPASS_PATHS`), para que
sondas externas possam bater por IP.

### HTTPS

Com `APP_REQUIRE_HTTPS=true`, requisições inseguras são redirecionadas (303). Requisição
de loopback é isenta, para não impedir diagnóstico local.

### Confiança em proxy

`app/web_security.py::_trust_proxy_headers` só confia em `X-Forwarded-*` quando:

1. `APP_TRUST_PROXY_HEADERS=true`, **e**
2. o `REMOTE_ADDR` está dentro de `APP_TRUSTED_PROXY_CIDRS`

Ambas as condições. Confiar em `X-Forwarded-For` sem checar quem enviou permite que
qualquer cliente forje a própria origem — e a origem alimenta rate limit, lockout e
trilha de auditoria.

---

## 10. Cabeçalhos de segurança

**Onde:** `app/web_security.py::security_headers`, aplicados no `after_request` com
`setdefault` (uma rota pode sobrescrever conscientemente).

| Cabeçalho | Valor | Impede |
|---|---|---|
| `Content-Security-Policy` | `default-src 'self'` + `object-src 'none'` + `frame-ancestors 'none'` + `base-uri 'none'` | XSS, injeção de recurso externo, clickjacking |
| `X-Frame-Options` | `DENY` | Clickjacking (navegador antigo) |
| `X-Content-Type-Options` | `nosniff` | Execução de conteúdo por adivinhação de tipo |
| `Referrer-Policy` | `no-referrer` | Vazar URL com id de paciente para terceiros |
| `Permissions-Policy` | `geolocation=()`, `microphone=()`, `camera` conforme a rota | Acesso indevido a hardware |
| `Cache-Control` | `no-store, max-age=0` | PII em cache de navegador ou proxy |
| `Strict-Transport-Security` | 1 ano, só em requisição segura | Downgrade para HTTP |

A CSP é restritiva o bastante para **proibir script inline**. É por isso que o
JavaScript da aplicação é servido como arquivo pelo blueprint `public.py` — se você
tentar embutir `<script>` num template, ele não executa.

O `camera=(self)` só é liberado na rota que captura foto de paciente.

---

## 11. Entrada: limites e allowlist de campos

Duas funções em `app/web_security.py`:

- **`read_form`** — recusa corpo maior que `MAX_FORM_BYTES` (220 KB por padrão) antes
  de ler. Limite antes de alocar, não depois.
- **`require_form_fields`** — recusa o formulário se vier **qualquer** campo fora do
  contrato explícito. É allowlist, não denylist: um campo inesperado é erro, não algo
  a ignorar.

Os limites por campo (`MAX_NAME_LENGTH`, `MAX_NOTES_LENGTH`,
`MAX_PATIENT_PHOTO_BYTES`, …) estão em `app/config.py`.

---

## 12. Segredo da instalação — `APP_SECRET_KEY`

Esta chave é a raiz de quase tudo:

- Deriva a chave AES do envelope de software
- Chaveia o HMAC dos índices cegos (CPF, prontuário, trigramas de nome)
- Chaveia a cadeia de hash da auditoria
- Assina o CSRF anônimo do login

### O guard C-04

Três componentes **recusam ser construídos** com chave vazia:
`PatientLookupIndex`, `AuditIntegrityService` e o envelope de software.

O motivo está nos comentários: antes havia *fallbacks* públicos (strings fixas no
código). Com um pepper conhecido, o índice cego vira reversível por qualquer um que
leia o repositório, e a cadeia de auditoria vira forjável. Um fallback silencioso é
pior que uma falha ruidosa.

### A limitação que você precisa saber

**A chave não é rotacionável pelo desenho atual.** Trocá-la torna ilegíveis os dados
cifrados com a anterior, invalida os índices cegos e quebra a verificação da cadeia de
auditoria. O procedimento honesto está em
[`docs/runbook-operacao.md`](../runbook-operacao.md) §1.

---

## 13. Trilha de auditoria à prova de adulteração

**Onde:** `app/services/audit_integrity.py`, tabela `audit_logs`.

Cada evento guarda `prev_hash` (o `event_hash` do evento anterior) e seu próprio
`event_hash`, um HMAC-SHA256 sobre todos os campos **mais** o `prev_hash`.

Consequência: alterar ou apagar um evento no meio quebra a cadeia de todos os
seguintes. `audit_service.verify_chain()` detecta.

A comparação usa `hmac.compare_digest` mesmo sendo de digests internos — convenção
criptográfica e defesa contra *timing oracle* caso a função venha a ser usada em
contexto adversário (M-04).

Um trigger PL/pgSQL incrementa `audit_chain_state.revision` a cada INSERT/UPDATE/DELETE
em `audit_logs`, servindo como detector barato de escrita.

### Sanitização obrigatória

`app/services/audit_sanitizer.py::AuditMetadataSanitizer` remove PII dos metadados
antes de gravar. **Nunca registre metadado sem passar por ele** — a trilha é lida por
auditores e não pode virar um segundo banco de dados pessoais.

---

## 14. Anonimização, não deleção

Remover paciente **não apaga a linha**. O sistema:

1. Marca `is_active = false` e preenche `anonymized_at`
2. Limpa os campos de PII
3. Apaga foto e template biométrico
4. **Preserva o histórico de presença**, para auditoria

Exige reautenticação vinculada ao id do paciente, de uso único.

Consulte o [inventário de dados](../dados-e-privacidade.md) para identificar
os registros preservados e os limites da remoção lógica.

---

## 15. Checklist antes de mexer em segurança

- [ ] A rota chama `_require_permission` com a permissão certa?
- [ ] Todo POST valida CSRF?
- [ ] A ação é sensível? Então precisa de `_require_recent_reauth_or_redirect` com
      `scope` **e** `target_id`.
- [ ] A consulta filtra por unidade quando o usuário não é admin?
- [ ] Algum metadado de auditoria passa PII sem sanitizar?
- [ ] Se a rota é pública, ela foi adicionada a `PUBLIC_FLASK_PATHS`?
- [ ] `python -m unittest tests.test_web_security tests.test_unit_access tests.test_auth_audit`
      passa?

---

**Próximo:** [05 — Dados e persistência](05-dados-e-persistencia.md).
