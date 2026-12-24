# 07 — Testes e o gate de validação

**Camada 2.** Como rodar, como escrever, e o que bloqueia um merge.

---

## 1. O gate de validação

Antes de declarar qualquer tarefa concluída, cinco comandos precisam sair limpos:

```bash
python -m flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics
python -m flake8 . --count --max-complexity=10 --max-line-length=127 --statistics
python -m pyright --pythonplatform Linux app
python -m pyright --pythonplatform Windows app
python -m compileall app tests
```

Todos devem retornar **0 erros** numa árvore saudável.

### Por que pyright roda duas vezes

Esta é a armadilha mais cara do gate, e vale entender.

O pyright resolve `os.name` e `sys.platform` **estaticamente**. Em Linux, o typeshed
tipa `os.name` como `Literal['posix']`, então este bloco de `data_protection.py`:

```python
if os.name == "nt":
    from ctypes import windll as _native_windll
else:
    _native_windll = None
```

…tem o ramo do Windows considerado **inalcançável**. No Windows acontece o inverso.

Resultado: rodar só `pyright app` numa máquina Windows deixa metade do módulo de
proteção de dados **sem verificação**, e o erro só aparece no runner Ubuntu da CI.
Isso já quebrou o build uma vez.

**Rode as duas plataformas antes de empurrar.** Não confie no gate de uma só.

### Os limites do flake8

| Regra | Valor | Por quê |
|---|---|---|
| `max-line-length` | 127 | Cabe em tela dividida sem quebrar |
| `max-complexity` | 10 | Complexidade ciclomática — função acima disso precisa ser dividida |

As exceções ficam em `.flake8`, em `per-file-ignores`, cada uma com comentário
explicando o motivo:

| Alvo | Ignora | Por quê |
|---|---|---|
| `app/web_view_*.py` | `E501,E117,E125` | O CSS da aplicação é uma string Python; as linhas longas são regras de CSS |
| `app/database.py` | `E501` | Comandos DDL longos |
| `app/services/audit_repository.py` | `E501` | SQL longo |
| `app/services/patient_repository.py` | `E501` | SQL longo |
| `tests/*.py` | `E501` | Asserções longas |
| `scripts/*.py` | `E402` | Os scripts ajustam `sys.path` antes de importar `app` |

> **Ao mexer nessa lista, teste com `--isolated`.** Sem essa flag o flake8 continua
> lendo o próprio `.flake8`, então um teste de "essa exceção ainda é necessária?"
> passa mesmo quando a resposta é sim:

```bash
python -m flake8 app/database.py --isolated --max-line-length=127 --max-complexity=10
```

---

## 2. Rodar a suíte

### Pré-requisito

`APP_TEST_DATABASE_URL` precisa apontar para um banco PostgreSQL **de teste**, separado
do de desenvolvimento.

```powershell
$env:APP_TEST_DATABASE_URL = "postgresql://user:senha@localhost:5432/presenca_clinica_test"
```

> **Nunca aponte para o banco de desenvolvimento.** Os testes criam e derrubam schema.
> Há uma trava (`drop_database_schema` recusa apagar `public`), mas não conte com ela.

### Suíte completa

```bash
python -m unittest discover -s tests -v
```

**A duração depende do ambiente** — a suíte combina testes puros e integração
com PostgreSQL real. Consulte os comandos de validação em
[qualidade e testes](../qualidade-e-testes.md). Durante o
desenvolvimento, prefira alvos específicos.

### Módulo específico

```bash
python -m unittest tests.test_web -v
```

### Um único caso

```bash
python -m unittest tests.test_web.WebFlowTests.test_admin_can_create_and_update_users_with_rbac -v
```

### E o pytest?

A CI roda `pytest`, e isso **não é contradição**: os testes são escritos com `unittest`
da biblioteca padrão, e o pytest os executa nativamente. Não há `pytest.ini` nem
`conftest.py` — a descoberta padrão encontra `tests/`. Use o que preferir.

---

## 3. Os módulos de teste

| Módulo | Cobre |
|---|---|
| `test_web.py` | Rotas, fluxos de ponta a ponta, RBAC na interface |
| `test_web_security.py` | Cookies, CSRF, Host, HTTPS, proxy, cabeçalhos |
| `test_services.py` | Regra de negócio dos serviços |
| `test_encryption.py` | Cifra em repouso, os dois backends, migração de formato |
| `test_auth_audit.py` | Autenticação e trilha de auditoria |
| `test_unit_access.py` | Controle horizontal por unidade (A-08) |
| `test_two_factor.py` | TOTP e códigos de backup |
| `test_postgres_migration.py` | Schema e migradores |
| `test_name_search.py` | Busca por trigramas |
| `test_biometric_integration.py` | Contrato do provider biométrico: validação de boot, leitor indisponível, sonda e o verificador de conformidade |
| `test_architecture.py` | **Guardião arquitetural** — ver seção 5 |
| `test_config.py` | Leitura de configuração |
| `test_logging.py` | Logging estruturado e `request_id` |
| `test_runtime.py` | Inicialização explícita |
| `test_cli.py` | Entrada de linha de comando |
| `test_seed_scripts.py` | Scripts de seed e seus guards |
| `test_formatting.py` | Formatação de data em pt-BR |
| `postgres_helpers.py` | Utilitário, não é teste |

---

## 4. Escrever um teste

### O padrão

```python
class MinhaFuncionalidadeTests(unittest.TestCase):
    def setUp(self) -> None:
        require_postgres_url()        # falha rápido se o ambiente não está pronto
        # ... constrói serviços e inicializa runtime em schema isolado

    def tearDown(self) -> None:
        # ... derruba o schema

    def test_descricao_do_comportamento(self) -> None:
        """Docstring em português dizendo o que está sendo validado."""
        ...
```

### Regras do projeto

1. **Sem mock de banco.** Use PostgreSQL real, em schema isolado. Um mock testaria a
   sua imaginação sobre o PostgreSQL, não o PostgreSQL — e boa parte da lógica deste
   sistema (índice GIN, índice parcial, trigger, advisory lock) só existe lá.
2. **Teste o caso negativo.** Se você acrescenta uma permissão, teste também o papel que
   **não** deve tê-la. Segurança sem teste negativo é decoração.
3. **Docstring em português.** É regra do projeto, válida para documentação e
   comentários de código.
4. **Nome do teste descreve o comportamento**, não o método chamado.

### Patch de configuração

Como `config.py` lê o ambiente **na importação**, alterar `os.environ` dentro do teste
não muda nada. Faça patch do atributo do módulo:

```python
with mock.patch.object(app.web_security, "APP_REQUIRE_HTTPS", True):
    ...
```

Os alvos válidos estão no `__all__` de `app/web_security.py`. O kill-switch do setup é
`app.blueprints.auth.APP_SETUP_ENABLED`.

---

## 5. `test_architecture.py` — o guardião

Este módulo não testa comportamento. Testa que a **arquitetura não regrediu**:

1. `PresencaClinicaWebApp` não herda nenhuma classe `*Mixin`
2. `app/web.py` não importa nenhum `*Mixin` (verificado por análise de AST)
3. `app/templates/` existe e contém os templates essenciais

Ele existe porque a camada web já foi ~23 mixins acoplados por herança múltipla, e a
migração para Flask custou caro. **Se você quebrar esses testes, não os "conserte"
ajustando a asserção** — o teste está certo e a mudança está errada. Ver capítulo
[09](09-historico-de-decisoes.md).

---

## 6. Testes que dependem de plataforma

Os testes de **DPAPI são exclusivos do Windows**. Em Linux eles são pulados, e no lugar
rodam os testes do backend de software (`SoftwareBackendEncryptionAtRestTests`).

**Consequência:** a CI (Ubuntu) **não exercita o caminho DPAPI**. Se você alterar
`data_protection.py`, rode a suíte também no Windows antes de empurrar — o verde da CI
não cobre metade do módulo.

---

## 7. A CI

`.github/workflows/python-app.yml`, dois jobs independentes:

### `quality`

Ubuntu + serviço PostgreSQL 16. Na ordem:

1. **`Audit dependencies`** — `pip_audit` sobre `requirements.txt` **e**
   `requirements.lock`
2. **`Lint with flake8`** — os dois comandos
3. **`Type-check with pyright`** — as duas plataformas
4. **`Byte-compile sources`** — `app`, `tests`, `scripts`
5. **`Test with pytest`** — a suíte completa

### `docker`

Verifica a imagem da aplicação: constrói a imagem, sobe o `docker compose`, espera
`/readyz` responder 200 e confere `/health`. Em caso de falha, despeja os logs. Derruba
tudo no fim.

Este job é o que garante que a imagem entregue **realmente sobe** — não só que o código
compila.

### Auditoria de dependências na execução do CI

O workflow roda em push/PR para `main`. Se uma vulnerabilidade for publicada,
a auditoria poderá apontá-la na próxima execução. Não existe agendamento que
dispare automaticamente no momento da publicação de uma CVE.

---

## 8. Ordem recomendada antes de empurrar

```bash
# 1. Rápido — o módulo que você mexeu
python -m unittest tests.test_web -v

# 2. Gate estático (segundos)
python -m flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics
python -m flake8 . --count --max-complexity=10 --max-line-length=127 --statistics
python -m pyright --pythonplatform Linux app
python -m pyright --pythonplatform Windows app
python -m compileall app tests

# 3. Suíte completa (duração conforme o ambiente)
python -m unittest discover -s tests

# 4. Auditoria de dependências, se mexeu em requirements
python -m pip_audit -r requirements.txt
python -m pip_audit -r requirements.lock
```

---

## 9. Se um teste demora demais

Antes de esperar mais, verifique:

- `APP_TEST_DATABASE_URL` está definida e aponta para banco alcançável?
- O PostgreSQL está de pé? (`SELECT 1` manual resolve a dúvida em segundos)
- O processo está vivo e consumindo CPU, ou travado?

Um teste que fica pendurado quase sempre é conexão de banco esperando timeout — não é
lentidão, é falha silenciosa.

---

**Próximo:** [08 — Depuração e armadilhas](08-depuracao-e-armadilhas.md).
