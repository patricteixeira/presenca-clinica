# 08 — Depuração e armadilhas

**Camada 2.** As pegadinhas conhecidas deste sistema. Leia **antes** de perder tempo
com elas, não depois.

Cada item segue o mesmo formato: **sintoma**, **causa**, **solução**.

---

## 1. Armadilhas de Flask e Jinja

### 1.1 O status HTTP vem em MAIÚSCULAS

**Sintoma.** Um teste falha comparando `"303 SEE OTHER"` com `"303 See Other"`.

**Causa.** O Werkzeug normaliza o *reason-phrase* HTTP para maiúsculas. Os testes deste
projeto congelam Title Case.

**Solução.** Não monte `Response` à mão. Use os helpers de `app/web_render.py`
(`html_response`, `redirect_response`, `error_response`), que já forçam:

```python
response.status = "303 See Other"
```

Se precisar de um status novo em código próprio, force explicitamente do mesmo jeito.

### 1.2 A URL aparece com `&amp;` no HTML

Isso é a representação correta de `&` em um atributo HTML. O navegador interpreta
`href="/patients?page=2&amp;q=joao"` como `/patients?page=2&q=joao`.

Se a navegação perde parâmetros, confira a URL interpretada e a montagem dos
parâmetros. Não acrescente `|safe` para resolver a presença normal de `&amp;`.
O filtro desativa o escape e só cabe em HTML explicitamente confiável. Um teste
legado de igualdade textual pode exigir representação específica; não confunda
essa compatibilidade com uma necessidade do navegador.

### 1.3 A página de erro aparece com o menu de alguém logado

**Sintoma.** `error.html` renderiza com a navegação completa.

**Causa.** O `context_processor` injeta `auth_session` em todo template.

**Solução.** Já resolvida no código: `error.html` recebe `auth_session=None`
explicitamente. Isso funciona porque **valores passados a `render_template` vencem os do
context processor**. Se você criar outra página que precise do shell deslogado, faça o
mesmo.

### 1.4 A rota nova só redireciona para `/login`

**Sintoma.** Você criou uma rota pública e ela nunca é alcançada.

**Causa.** O `before_request` redireciona qualquer caminho fora de `PUBLIC_FLASK_PATHS`
quando não há sessão.

**Solução.** Acrescente o caminho ao conjunto certo em `app/factory.py`:

| Conjunto | Quando usar |
|---|---|
| `PUBLIC_FLASK_PATHS` | Não exige sessão |
| `SETUP_BYPASS_PATHS` | Precisa funcionar antes de existir usuário |
| `MFA_FLASK_PATHS` | Alcançável por sessão `mfa_pending` |
| `INFRA_BYPASS_PATHS` | Sonda externa; isenta Host e HTTPS |

### 1.5 O `<script>` inline não executa

**Sintoma.** JavaScript embutido no template é ignorado; o console mostra violação de
CSP.

**Causa.** A `Content-Security-Policy` define `script-src 'self'` — sem `unsafe-inline`.

**Solução.** Sirva o script como arquivo pelo blueprint `public.py`, como os scripts de
foto e ficha já fazem. **Não relaxe a CSP** para resolver um problema de conveniência.

---

## 2. Armadilhas de configuração

### 2.1 Mudei a variável de ambiente e nada mudou

**Causa.** `app/config.py` lê o ambiente **uma vez, na importação**, e converte em
constante de módulo.

**Solução.** Reinicie o processo. Em teste, faça patch do atributo do módulo:

```python
mock.patch.object(app.web_security, "APP_REQUIRE_HTTPS", True)
```

Os alvos válidos estão no `__all__` de `app/web_security.py`.

### 2.2 Os alvos de patch mudaram de lugar

**Sintoma.** Um teste antigo faz patch de `app.web_request` ou `app.web_dispatch_public`
e falha com `ModuleNotFoundError`.

**Causa.** A migração para Flask consolidou esses módulos em `app/web_security.py`.

**Solução.** Use `app.web_security.<CONSTANTE>`. O kill-switch do setup é
`app.blueprints.auth.APP_SETUP_ENABLED`.

---

## 3. Armadilhas de verificação de tipos

### 3.1 pyright limpo na sua máquina, quebrado na CI

**Sintoma.** `python -m pyright app` dá 0 erros no Windows; a CI (Ubuntu) acusa
`Cannot access attribute "crypt32" for class "None"` em `data_protection.py`.

**Causa.** O pyright resolve `os.name` estaticamente. Em Linux, o typeshed tipa
`os.name` como `Literal['posix']`, o ramo `if os.name == "nt"` vira inalcançável, e
`windll` fica declarado apenas como `None`. No Windows acontece o inverso — o ramo
`else` é que fica sem análise.

**Consequência que importa:** rodar uma plataforma só deixa **metade** do módulo de
proteção de dados sem verificação.

**Solução.** Rode as duas:

```bash
python -m pyright --pythonplatform Linux app
python -m pyright --pythonplatform Windows app
```

No código, o padrão já adotado é reexpor o símbolo como `Any`:

```python
if os.name == "nt":
    from ctypes import windll as _native_windll
else:
    _native_windll = None

windll: Any = _native_windll
```

Se você acrescentar outro trecho dependente de plataforma, siga o mesmo padrão.

---

## 4. Armadilhas de dados

### 4.1 O `WHERE` por nome, CPF ou prontuário nunca casa

**Causa.** A coluna guarda ciphertext.

**Solução.** Use o índice cego. Para CPF e prontuário,
`PatientLookupIndex.document_lookup_value` / `medical_record_lookup_value`. Para nome,
os trigramas com `@>`. Ver capítulo [05](05-dados-e-persistencia.md) §5.

### 4.2 A busca por nome parou de funcionar, sem erro

**Causa.** Alguém alterou `PatientLookupIndex._normalize_name`. Os trigramas gravados
foram gerados com a normalização antiga e não batem mais com os da consulta.

**Solução.** A normalização de gravação e de busca precisa ser **idêntica**. Se a
mudança for necessária, reprocesse a base com
`PatientStorageMigrator.migrate_name_trigrams` — e limpe `full_name_trigrams` antes,
porque o migrador só popula quem está vazio.

### 4.3 O dado não decifra depois de restaurar um backup

**Causa provável, em ordem:**

1. **Backend DPAPI e máquina diferente.** DPAPI amarra a chave à conta/máquina de
   origem. Dump feito na máquina A é indecifrável na B. É a razão de o backend
   `software` ser o recomendado para produção.
2. **`APP_SECRET_KEY` diferente.** O envelope de software deriva a chave dela. Chave
   diferente, dado ilegível.
3. **`APP_DATA_PROTECTION_CONTEXT` diferente.** O contexto entra como AAD.

**Solução.** Confira a chave e o contexto antes de suspeitar do dump. Procedimento
completo em [`docs/runbook-operacao.md`](../runbook-operacao.md) §1 e §6.3.

> **A `APP_SECRET_KEY` não é rotacionável pelo desenho atual.** Se ela se perdeu, os
> dados cifrados se perderam. Não há caminho técnico de recuperação.

### 4.4 Índice criado em campo cifrado não faz nada

**Causa.** Indexar ciphertext não acelera busca por plaintext.

**Referência.** Já aconteceu: o schema tem
`DROP INDEX IF EXISTS idx_patients_full_name_lower` justamente para remover um índice
sobre `LOWER(full_name)` que era inútil (M-11).

### 4.5 Removi `ConnectionProxy` e tudo quebrou

**Causa.** Ele reescreve `INSERT` acrescentando `RETURNING id` para preencher
`lastrowid` — compatibilidade com código herdado do SQLite. Parece morto e não é.

**Solução.** Se for remover, migre **todos** os chamadores de `lastrowid` para
`RETURNING` explícito primeiro.

---

## 5. Armadilhas de segurança

### 5.1 O formulário é rejeitado com "campos não permitidos"

**Causa.** `ws.require_form_fields` é **allowlist**. Você acrescentou um campo ao
template e não ao conjunto permitido na rota.

**Solução.** Acrescente o nome do campo. É o passo mais esquecido da
[receita 1](06-receitas-de-manutencao.md).

### 5.2 A reauth libera mais do que deveria

**Sintoma.** Reautenticar para remover um paciente permite remover outro.

**Causa.** `target_id` não foi passado, ou foi passado como `0`.

**Solução.** Passe o alvo da operação: paciente em `patients:remove` e registro
em `receipts:view`. Os escopos globais `users:manage` e `audit:view` usam `0`.
Leitura/escrita não define, por si só, se existe um alvo individual.

### 5.3 O rate limit sumiu depois do restart

**Causa.** `InMemoryRateLimiter` é em memória, por desenho. Reiniciar zera; instâncias
diferentes não compartilham.

**Solução.** Não é bug. Para produção com mais de uma instância, é necessário um
limitador externo — registrado como limitação conhecida.

### 5.4 Um componente recusa subir dizendo que exige `APP_SECRET_KEY`

**Causa.** É o guard C-04. `PatientLookupIndex`, `AuditIntegrityService` e o envelope de
software **recusam** ser construídos com chave vazia.

**Por que é assim.** Antes havia fallbacks com strings fixas no código. Com um pepper
público, o índice cego vira reversível e a cadeia de auditoria vira forjável por quem
leia o repositório. Falha ruidosa é melhor que degradação silenciosa.

**Solução.** Defina `APP_SECRET_KEY`. Não reintroduza fallback.

---

## 6. Armadilhas de arquitetura

### 6.1 `test_architecture.py` quebrou

**Causa.** Alguma classe `*Mixin` reapareceu no app, ou `app/web.py` voltou a importar
uma.

**Solução.** **Não ajuste a asserção.** O teste está certo. A camada web já foi ~23
mixins acoplados por herança múltipla, e desfazer isso custou uma migração inteira. Ver
capítulo [09](09-historico-de-decisoes.md).

### 6.2 Os nomes `legacy_app` e `LEGACY_APP` confundem

**Causa.** São resíduo da migração, mantidos por compatibilidade de interface.

**Realidade atual.** `PresencaClinicaWebApp` não herda nada (MRO
`[PresencaClinicaWebApp, object]`) e é apenas o dono dos serviços mais um adaptador WSGI
fino. `LEGACY_APP` na config do Flask é só o canal para os blueprints alcançarem os
serviços.

---

## 7. Armadilhas de teste e ambiente

### 7.1 A suíte apagou meu banco de desenvolvimento

**Causa.** `APP_TEST_DATABASE_URL` apontava para o banco de dev.

**Prevenção.** Aponte sempre para um banco separado. Existe uma trava
(`drop_database_schema` recusa apagar `public`), mas ela não cobre todos os caminhos.

### 7.2 CI verde não significa DPAPI testado

**Causa.** A CI roda em Ubuntu; os testes de DPAPI são pulados lá.

**Solução.** Se você mexeu em `data_protection.py`, rode a suíte no Windows também.

### 7.3 Um processo em segundo plano parece travado

**Antes de esperar mais**, verifique nesta ordem:

1. Há saída parcial? (o arquivo de log cresce?)
2. A configuração está certa? (nome do banco, host, porta, variável de ambiente)
3. O processo está vivo e consumindo CPU, ou pendurado?

Teste que fica pendurado quase sempre é conexão de banco esperando timeout — falha
silenciosa, não lentidão.

---

## 8. Ferramentas de diagnóstico

### Correlacionar logs

Toda resposta traz `X-Request-Id`. Em produção os logs são JSON de uma linha:

```bash
jq 'select(.request_id == "<id>")' app.log
```

### Access log

```powershell
$env:APP_ENABLE_ACCESS_LOGS = "true"
python main.py
```

Registra método, rota, status, duração, `request_id`, origem e id do ator. **Nunca**
corpo, query ou PII.

### Sondas

| Rota | Verifica |
|---|---|
| `/health` | Só que o processo responde (responde mesmo com banco fora) |
| `/readyz` | Executa `SELECT 1` no PostgreSQL |

### Decifrar um valor manualmente (Windows)

```python
from app.services.data_protection import DataProtector
protector = DataProtector(enabled=True, scope="user")
# Use um valor de teste e o mesmo purpose/contexto usados na gravação.
texto = protector.decrypt_text(valor_cifrado_de_teste, purpose="patient.full_name")
```

### Verificar a integridade da trilha

```python
audit_service.verify_chain()
```

Se falhar, **não continue gravando eventos**. Procedimento em
[`docs/runbook-operacao.md`](../runbook-operacao.md) §6.2.

---

## 9. Tabela de referência rápida

| Sintoma | Vá para |
|---|---|
| Status HTTP em maiúsculas | §1.1 |
| Link com `&amp;` | §1.2 |
| Rota nova redireciona para `/login` | §1.4 |
| `<script>` inline não roda | §1.5 |
| Variável de ambiente ignorada | §2.1 |
| pyright limpo local, quebrado na CI | §3.1 |
| `WHERE` em campo de PII não casa | §4.1 |
| Busca por nome parou sem erro | §4.2 |
| Dado ilegível após restore | §4.3 |
| "Campos não permitidos" | §5.1 |
| Reauth liberando demais | §5.2 |
| "exige APP_SECRET_KEY" | §5.4 |
| `test_architecture.py` vermelho | §6.1 |

---

**Próximo:** [09 — Histórico de decisões](09-historico-de-decisoes.md).
