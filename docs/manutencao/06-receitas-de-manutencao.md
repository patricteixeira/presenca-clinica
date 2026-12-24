# 06 — Receitas de manutenção

**Camada 2.** Alterações reais, com **todos** os arquivos a tocar e na ordem certa.

Cada receita termina com o comando de teste específico. Rode-o antes do gate completo —
isso reduz a espera durante ajustes; a duração depende do alvo e do ambiente.

---

## Receita 0 — A anatomia de uma rota

Antes das receitas, leia uma rota real de ponta a ponta. Esta é `POST /patients/remove`,
resumida — é a mais completa do sistema porque usa **todos** os mecanismos de proteção.

```python
@operations_bp.route("/patients/remove", methods=["POST"])
def patients_remove() -> Response:
    """Anonimização (remoção lógica) de paciente. Exige reauth com binding ao alvo (A-05)."""
    form = _read_form()
    _require_csrf_from_form(form)                    # 1. CSRF
    _require_permission("patients:edit")             # 2. permissão vertical
    legacy = _legacy()
    auth_session = g.auth_session
    patient_id = _int_or_none(form.get("patient_id", "").strip())

    reauth_redirect = _require_recent_reauth_or_redirect(   # 3. reauth com alvo
        next_path=next_path, scope="patients:remove", target_id=patient_id or 0,
    )
    if reauth_redirect is not None:
        return reauth_redirect

    target = legacy.patient_service.get_patient(patient_id)
    if target is not None and not can_access_patient(auth_session.user, target.unit_id):
        return error_response("Acesso não autorizado.", status="403 Forbidden")   # 4. unidade

    ws.require_form_fields(form, {"csrf_token", "patient_id"})                     # 5. allowlist

    patient = legacy.patient_service.remove_patient_from_system(patient_id)        # 6. serviço

    legacy._audit(                                                                 # 7. auditoria
        actor_user_id=..., action="patient.removed", entity_type="patient", ...
    )
    legacy.auth_service.clear_session_reauthentication(auth_session.session.id)    # 8. queima reauth
    return _redirect_response("/patients?" + urlencode({"status": "removed"}))
```

**Os oito passos são o gabarito.** Uma rota de escrita sensível tem todos; uma rota de
leitura simples tem só 2, 4 e 6.

Os três helpers de guarda vivem no topo de cada blueprint: `_require_permission`,
`_require_csrf_from_form`, `_require_recent_reauth_or_redirect`.

---

## Receita 1 — Adicionar um campo ao paciente

O caso mais comum, e o que atravessa mais camadas. Exemplo: acrescentar
`responsavel_legal`. Antes da implementação, especifique entrada/saída e limites,
escreva um teste de cadastro/edição do novo campo e confirme a falha. Os passos
abaixo são o mapa da implementação para fazer esse teste passar.

### 1.1 Schema — `app/database.py`

Em `_schema_statements()`, **depois** do `CREATE TABLE patients`, acrescente:

```python
"ALTER TABLE patients ADD COLUMN IF NOT EXISTS responsavel_legal TEXT NOT NULL DEFAULT ''",
```

### 1.2 Modelo — `app/models.py`

Acrescente o campo à dataclass `Patient`. **Atenção à ordem:** campos sem valor padrão
precisam vir antes dos que têm. Se o campo for opcional, dê `= ""`.

```python
@dataclass(slots=True)
class Patient:
    ...
    responsavel_legal: str = ""
```

### 1.3 Limite de tamanho — `app/config.py`

```python
MAX_RESPONSAVEL_LENGTH = 120
```

### 1.4 Repositório — `app/services/patient_repository.py`

O maior trabalho. Toque:

- `PatientWriteData` — o dataclass de escrita
- O `INSERT` — coluna e placeholder `%s`
- O `UPDATE`
- Todos os `SELECT` que montam `Patient`
- A função que mapeia linha → `Patient`

**Se o campo for PII**, cifre na escrita e decifre na leitura, seguindo exatamente o que
os campos vizinhos (`full_name`, `phone`) já fazem. Não invente um caminho novo.

### 1.5 Serviço — `app/services/patient_service.py`

Validação e regra de negócio: obrigatoriedade, tamanho, normalização.

### 1.6 Rota — `app/blueprints/operations.py`

Atualize o recebimento e a renderização:

- Acrescente o nome do campo ao conjunto passado a `ws.require_form_fields(...)` —
  **senão o formulário inteiro é rejeitado** pela allowlist
- Repasse o valor ao serviço
- Inclua o campo em `_patient_form_values` para preencher `form_values` na renderização

### 1.7 Template — `app/templates/patients/form.html`

Use a macro existente:

```jinja
{{ text_input("Responsável legal", "responsavel_legal", form_values.responsavel_legal, "Nome do responsável") }}
```

### 1.8 Exibição — `app/web_support.py`

Se o campo aparece em API ou listagem, acrescente a `patient_to_dict`.

### 1.9 Teste

```bash
python -m unittest tests.test_services tests.test_postgres_migration -v
```

### Checklist

- [ ] `_schema_statements` — `ADD COLUMN IF NOT EXISTS`
- [ ] `models.Patient`
- [ ] `config.py` — limite
- [ ] `PatientWriteData`, INSERT, UPDATE, SELECT, mapeamento
- [ ] Cifra, se for PII
- [ ] Validação no serviço
- [ ] **`require_form_fields`** ← o mais esquecido
- [ ] Template
- [ ] `patient_to_dict`, se exposto
- [ ] Teste

---

## Receita 2 — Adicionar uma rota

### 2.1 Escolha o blueprint

| Domínio | Arquivo |
|---|---|
| Asset, sonda, público | `public.py` |
| Login, setup, reauth | `auth.py` |
| Segundo fator | `mfa.py` |
| Paciente, presença, registro, API | `operations.py` |
| Usuário, auditoria | `admin.py` |

### 2.2 Escreva a função

```python
@operations_bp.route("/relatorios", methods=["GET"])
def relatorios() -> Response:
    """Relatório consolidado de presenças."""
    _require_permission("records:view")
    legacy = _legacy()
    dados = legacy.attendance_service.consolidar(...)
    return render_template("relatorios.html", dados=dados)
```

### 2.3 Se for POST, adicione as guardas

```python
form = _read_form()
_require_csrf_from_form(form)
_require_permission("...")
ws.require_form_fields(form, {"csrf_token", "campo_a", "campo_b"})
```

### 2.4 Se for sensível, adicione reauth

```python
redirect = _require_recent_reauth_or_redirect(
    next_path="/relatorios", scope="relatorios:exportar", target_id=registro_id or 0,
)
if redirect is not None:
    return redirect
```

### 2.5 Se for pública — `app/factory.py`

Acrescente o caminho a `PUBLIC_FLASK_PATHS`. Se ela precisar funcionar **antes de
existir usuário**, acrescente também a `SETUP_BYPASS_PATHS`. Se for sonda de
infraestrutura, a `INFRA_BYPASS_PATHS`.

> **Esquecer este passo é a causa mais comum de "minha rota nova só redireciona para
> /login".**

### 2.6 Template e menu

Crie o template estendendo `layout.html`. Para o item de menu, use a flag de permissão
do `context_processor`:

```jinja
{% if can_records_view %}
  <a href="/relatorios">Relatórios</a>
{% endif %}
```

### 2.7 Teste

Em `tests/test_web.py`, teste **duas** coisas: que a rota está registrada e que o
comportamento está certo — incluindo o caso negativo (papel sem permissão recebe 403).

```bash
python -m unittest tests.test_web -v
```

---

## Receita 3 — Adicionar uma permissão

### 3.1 `app/services/auth_common.py`

Acrescente a string ao conjunto de cada papel que deve tê-la:

```python
ROLE_PERMISSIONS = {
    ROLE_ADMIN: { ..., "relatorios:export" },
    ROLE_AUDITORIA: { ..., "relatorios:export" },
}
```

### 3.2 Use na rota

```python
_require_permission("relatorios:export")
```

### 3.3 Se controlar item de menu — `app/factory.py`

Acrescente a flag no `context_processor`:

```python
"can_relatorios_export": _can("relatorios:export"),
```

### 3.4 Teste

```bash
python -m unittest tests.test_unit_access tests.test_web -v
```

Teste os três papéis, inclusive quem **não** deve ter a permissão.

---

## Receita 4 — Adicionar um papel

Mais invasivo do que parece.

1. **`auth_common.py`** — constante `ROLE_X = "x"`, entrada em `ROLE_OPTIONS` e conjunto
   próprio em `ROLE_PERMISSIONS`
2. **`web_support.py::role_label`** — rótulo em português para a interface
3. **`_macros.html::role_options`** — a macro do `<select>` de papel
4. **`can_access_patient`** — decida se o papel novo é irrestrito como admin. **Cuidado:
   o padrão deve ser restrito.** Papel novo que herda comportamento de admin por
   descuido é falha de segurança
5. **Teste** — `tests/test_unit_access.py` e `tests/test_web.py`

---

## Receita 5 — Mudar um limite ou timeout

Tudo em `app/config.py`. Alguns exigem cuidado:

| Constante | Cuidado |
|---|---|
| `SESSION_IDLE_MINUTES` | Aumentar amplia a janela do computador desbloqueado |
| `SESSION_ABSOLUTE_MINUTES` | Teto rígido; aumentar amplia a janela de cookie roubado |
| `REAUTH_WINDOW_MINUTES` | **Não estenda sem revisão de segurança** — ver capítulo 04 |
| `MAX_FORM_BYTES` | Aumentar amplia superfície de exaustão de memória |
| `LOGIN_FAILURE_LIMIT_*` | Aumentar enfraquece a proteção contra força bruta |
| `RATE_LIMIT_*` | Idem |

**Lembre-se:** `config.py` lê o ambiente **na importação**. Mudar variável de ambiente
não afeta processo já rodando — reinicie.

---

## Receita 6 — Trocar o provider biométrico

O ponto de extensão permite instalar um conector sem alterar as regras de pacientes
e presença. O fornecedor precisa entregar a adaptação ao SDK e a captura no posto.
Siga o [roteiro do leitor](../configurar-leitor.md).

### 6.1 O fornecedor implementa o contrato

```python
class LeitorExemplo:
    provider_name = "leitor-exemplo"

    def enroll(self, sample: str) -> BiometricTemplate:
        ...

    def verify(self, sample: str, template: BiometricTemplate) -> BiometricVerification:
        ...
```

Contrato completo: [`docs/integracao-biometrica.md`](../integracao-biometrica.md).

### 6.2 Empacote junto da aplicação

O módulo precisa ser importável pelo Python que roda a aplicação.

### 6.3 Prove a conformidade antes de ligar

```bash
python scripts/verificar_provider.py integracao.leitor:LeitorExemplo
```

Sem amostras, verifica parte do contrato e pode pular o ciclo real. O construtor
do conector ainda pode depender do SDK/ambiente do fabricante. Leia também avisos e
itens pulados: saída 0 significa que as verificações executadas não reprovaram,
sem comprovar o leitor. A homologação exige captura e fluxo reais no ambiente de uso.

Com o leitor conectado, o modo completo exercita o ciclo real:

```bash
python scripts/verificar_provider.py integracao.leitor:LeitorExemplo \
    --amostra "REFERENCIA_DE_CAPTURA_DE_TESTE" \
    --amostra-errada "REFERENCIA_DE_OUTRA_CAPTURA_DE_TESTE"
```

Use referências de teste reutilizáveis, pois o verificador reaproveita a amostra.
Não passe imagens/templates de pacientes nos argumentos. Exija o relatório e os
testes do fluxo web descritos no roteiro do leitor; o comando sozinho não é o aceite.

### 6.4 Aponte a variável

```bash
APP_BIOMETRIC_PROVIDER="integracao.leitor:LeitorExemplo"
```

`resolve_biometric_provider` valida o contrato **no boot** e recusa subir com mensagem
explícita quando: falta `enroll`/`verify`/`provider_name`, o construtor exige
argumentos, a assinatura de `enroll`/`verify` é incompatível, ou `provider_name` está
vazio. Falhar no boot é melhor que um `TypeError` no meio de um cadastro de paciente.

### 6.5 Em produção, o mock é recusado

Sem `APP_BIOMETRIC_PROVIDER`, `APP_ENV=production` **não sobe** — a menos que
`APP_ALLOW_MOCK_BIOMETRICS=true` declare a aceitação consciente.

### 6.6 Dois sinais opcionais que valem exigir do fornecedor

| Sinal | O que resolve |
|---|---|
| `device_available=False` no `BiometricVerification` | Distingue **leitor quebrado** de **dedo errado**. Sem isso, a recepção vê "tente novamente" nos dois casos e insiste com o paciente na fila, sem ninguém descobrir que o sensor caiu |
| `self_test() -> bool` | Permite a `/readyz` reportar `biometric_reader`, para o monitoramento alertar a equipe técnica |

Ambos têm padrão seguro (o campo é `True`; a ausência do método vira `"nao-suportado"`),
então um conector que os ignore continua funcionando. Mas são a diferença entre a
equipe ser avisada e a recepção descobrir no balcão.

> **`/readyz` não retorna 503 por causa do leitor.** Com o sensor fora, o sistema
> continua disponível para consulta, folha e auditoria; a captura exigida no cadastro
> e na presença permanece dependente do equipamento — tirar a aplicação de rotação
> por um dispositivo USB seria pior que o problema.

---

## Receita 7 — Alterar a aparência

CSS em `app/web_view_styles.py`, servido pelo blueprint `public.py`.

> **A CSP proíbe estilo e script inline.** Não adianta pôr `<style>` no template — o
> navegador bloqueia. Se você realmente precisar de recurso externo (uma fonte, por
> exemplo), tem de ajustar a CSP em `web_security.py::security_headers`, e isso é uma
> decisão de segurança, não de estilo.

---

## Receita 8 — Adicionar um evento de auditoria

```python
legacy._audit(
    actor_user_id=auth_session.user.id if auth_session else None,
    action="relatorio.exportado",        # <dominio>.<verbo_no_particípio>
    entity_type="relatorio",
    entity_id=relatorio_id,
    path=request.path,
    source=g.client_source,
    metadata={"formato": "csv", "linhas": total},
)
```

### Regras

- **Nunca coloque PII no `metadata`.** Nem nome, nem CPF, nem prontuário. Ids numéricos
  e contadores, sim. O `AuditMetadataSanitizer` é a rede de proteção, não a licença
  para ser descuidado.
- Registre **também a falha**, não só o sucesso. Uma trilha que só tem sucesso não serve
  para investigar incidente.
- O `action` entra no hash da cadeia — mudar o nome de um evento existente não reescreve
  o passado, e nem deveria.

---

## Receita 9 — Adicionar uma variável de ambiente

1. **`app/config.py`** — leia com `_get_bool`, `_get_int` ou `_get_csv`, sempre com
   padrão seguro
2. **`.env.example`** — documente. É o catálogo que a equipe técnica lê
3. **Documentação** — se a variável muda comportamento operacional, atualize
   [`docs/implantacao-local.md`](../implantacao-local.md) e/ou
   [`DEPLOY.md`](../../DEPLOY.md)
4. **Teste** — `tests/test_config.py`

**Escolha do padrão:** o padrão precisa ser o comportamento **seguro**. Quem esquecer de
configurar deve receber o modo protegido, não o permissivo. É por isso que
`APP_ENCRYPT_DATA_AT_REST` é `True` por padrão e desligá-lo em produção exige uma
segunda variável explícita.

---

## Receita 10 — Investigar um erro em produção

1. **Pegue o `X-Request-Id`** da resposta (ou peça ao usuário a mensagem de erro).
2. **Filtre o log por ele.** Em produção os logs são JSON de uma linha:

```bash
jq 'select(.request_id == "<id>")' /var/log/presenca-clinica/app.log
```

3. **Ligue o access log** se precisar de mais contexto:
   `APP_ENABLE_ACCESS_LOGS=true` (método, rota, status, duração, ator — **nunca** corpo
   ou PII).
4. **Confira as sondas:** `/health` responde mesmo com banco fora; `/readyz` é quem
   testa o PostgreSQL.
5. **Se envolver dado ilegível**, vá ao capítulo
   [08](08-depuracao-e-armadilhas.md) §"dado não decifra".

Procedimentos de incidente: [`docs/runbook-operacao.md`](../runbook-operacao.md) §6.

---

## Receita 11 — Atualizar uma dependência

1. **Ajuste a faixa** em `requirements.txt`
2. **Regenere o lock em venv limpo** — o procedimento está no cabeçalho do próprio
   `requirements.lock`:

```bash
python -m venv .venv-lock
.venv-lock/Scripts/python -m pip install -r requirements.txt
.venv-lock/Scripts/python -m pip freeze > requirements.lock
```

   (Reponha o cabeçalho de comentários do arquivo depois do `freeze`.)

3. **Rode a suíte completa** — não só o módulo afetado
4. **Audite:**

```bash
python -m pip_audit -r requirements.txt
python -m pip_audit -r requirements.lock
```

> **Os dois arquivos importam.** `requirements.txt` é o que o desenvolvedor instala;
> `requirements.lock` é o que o **Dockerfile** instala — ou seja, o que vai para a
> imagem do aplicativo. Atualizar a faixa sem regenerar o lock deixa a imagem
> para trás.

---

## Receita 12 — Publicar uma versão

1. Gate completo verde (capítulo [07](07-testes-e-gate.md))
2. Suíte completa verde
3. Atualize a documentação afetada — é regra do projeto: nenhuma mudança relevante
   está concluída se a documentação correspondente ficou desatualizada
4. Confira o conteúdo versionado antes de criar uma tag. Exclua arquivos
   locais, dados, segredos e material de teste privado.
5. Antes de atualizar uma instalação, teste o backup e o retorno à versão anterior
   seguindo o [guia de operação](../runbook-operacao.md).

---

**Próximo:** [07 — Testes e o gate](07-testes-e-gate.md).
