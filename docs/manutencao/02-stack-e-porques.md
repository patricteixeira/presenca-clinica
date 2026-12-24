# 02 — O stack e os porquês

**Camada 2.** Este capítulo responde à pergunta que todo mantenedor novo faz na
primeira semana: *"por que isso foi feito assim?"*.

Muitas escolhas deste sistema parecem estranhas se você chegar esperando um projeto
Python web convencional — SQL escrito à mão, `unittest` em vez de pytest, nenhum ORM,
uma classe chamada `PresencaClinicaWebApp` que não faz quase nada. Nenhuma delas é
acidente.

> Um resumo em tabela das versões e algoritmos está em
> [`docs/tecnologias-e-versoes.md`](../tecnologias-e-versoes.md). Este capítulo é a
> versão longa, com as alternativas rejeitadas.

---

## 1. A restrição que explica quase tudo

Antes das tecnologias, o contexto. Quatro restrições moldaram o sistema inteiro:

1. **Dados pessoais sensíveis.** Biometria é dado sensível na LGPD (art. 5º, II).
   Vazamento não é incidente técnico — é incidente institucional com consequência
   jurídica.
2. **Baixo volume.** É um sistema interno de recepção, não um portal
   público. Dezenas de operações por hora, não milhares por segundo.
3. **Equipe de manutenção incerta e provavelmente pequena.** Pode ser uma pessoa de
   TI sem especialidade em Python.
4. **Alvo original Windows**, com necessidade posterior de rodar em Linux/Docker.

Quando uma decisão parecer conservadora demais, provavelmente ela está atendendo (1)
ou (3). Quando parecer simples demais, (2).

---

## 2. Flask — e por que não Django, FastAPI ou nada

### O que havia antes

A camada web foi **escrita à mão** originalmente: servidor `wsgiref`, roteamento
manual por comparação de strings, HTML montado com f-strings e cerca de **23 classes
`Web*Mixin`** compostas por herança múltipla.

Fonte: [`docs/arquitetura.md`](../arquitetura.md) §2.

O problema não era estética. Com 23 mixins numa cadeia de herança múltipla, o
*Method Resolution Order* do Python decide qual implementação vence — e essa decisão
fica implícita. Adicionar um mixin podia mudar silenciosamente o comportamento de
outro. Cada alteração era um risco não localizável.

### A migração

Foi feita pelo padrão *strangler* (substituição incremental, rota a rota, mantendo o
sistema funcionando), concluída em 2026-05-29. O teste `tests/test_architecture.py`
guarda o resultado: ele falha se qualquer `*Mixin` reaparecer.

### Por que Flask e não Django

| | Flask | Django |
|---|---|---|
| Roteamento, templates, hooks | Sim | Sim |
| ORM, admin, migrations, auth | Não (você escolhe) | Sim, acoplados |
| Curva para quem não conhece | Baixa | Alta |
| Controle sobre SQL e cifra | Total | Contra a corrente |

Django traz um ORM e um sistema de autenticação prontos. Aqui os dois seriam
**estorvo**, não vantagem: o sistema precisa de SQL explícito por causa dos índices
cegos (capítulo [05](05-dados-e-persistencia.md)) e de um fluxo de autenticação com
MFA obrigatório, reautenticação por escopo e trilha encadeada — nada disso é o
caminho padrão do `django.contrib.auth`. Lutar contra o framework é pior que não tê-lo.

### Por que não FastAPI

FastAPI é excelente para APIs JSON com validação por Pydantic e concorrência
assíncrona. Este sistema **renderiza HTML no servidor** e atende a um setor interno.
Flask atende ao fluxo atual. FastAPI também aceita funções síncronas; não exige
`async` em toda a cadeia. Não há benefício demonstrado para a troca de stack.

> **Racional inferido** — não há registro de FastAPI ter sido avaliado. A comparação
> acima foi derivada do perfil do sistema, não de documentação de época.

### Por que não continuar sem framework

É diretriz explícita do projeto: não reimplementar problema resolvido. O projeto já
pagou o preço uma vez. O teste
`tests/test_architecture.py` existe para impedir a reincidência — ele falha se
qualquer classe `*Mixin` reaparecer no app.

---

## 3. PostgreSQL — e as cicatrizes do SQLite

O sistema começou em **SQLite** e migrou para **PostgreSQL**. Você encontra vestígios
disso e vai se perguntar o que são:

| Vestígio | O que é |
|---|---|
| `app/database.py::CursorProxy` com `lastrowid` | SQLite expõe `lastrowid` após INSERT; PostgreSQL não. O proxy reescreve o INSERT acrescentando `RETURNING id` e preenche `lastrowid` |
| `app/database.py::ConnectionProxy.commit()` que não faz nada | Código herdado chamava `commit()`; `get_connection` já gerencia a transação |
| `DATABASE_PATH` em `config.py`, apontando para um `.db` | Hoje é usado apenas como **chave de identidade** para resolver qual banco/schema usar, não como arquivo |
| `tests/test_postgres_migration.py` | Testes da própria migração |

> **Não remova esses proxies sem ler o capítulo [08](08-depuracao-e-armadilhas.md).**
> Eles parecem código morto e não são.

### Por que PostgreSQL

O schema usa recursos e sintaxe específicos de PostgreSQL. Isso exige PostgreSQL
nos testes, embora nem todos os conceitos abaixo sejam exclusivos dele:

- **Índice GIN sobre array** — a busca por nome usa `full_name_trigrams TEXT[]` com
  índice GIN e operador de containment (`@>`). É o que permite buscar por nome sem
  descriptografar a base inteira.
- **Índice UNIQUE parcial** (também existe em SQLite) — `CREATE UNIQUE INDEX ... WHERE document_id_lookup <> ''`
  garante unicidade de CPF ignorando registros sem documento.
- **Triggers PL/pgSQL** — incrementam `audit_chain_state.revision` a cada escrita em
  `audit_logs`.

Além disso, `pg_advisory_xact_lock` dá um lock de aplicação usado em operações que não
podem correr em paralelo, e o modelo de concorrência do PostgreSQL suporta múltiplos
processos — SQLite trava o arquivo inteiro na escrita.

> **Racional inferido** — a decisão de migrar não está registrada em documento de
> época. Os recursos acima são a justificativa técnica visível no schema atual.

---

## 4. psycopg 3 direto — por que não há ORM

Esta é a decisão que mais estranha quem chega. Está registrada em
[`docs/tecnologias-e-versoes.md`](../tecnologias-e-versoes.md) §4, e vale desenvolver.

### O que um ORM esconderia

O sistema **não pode buscar paciente por nome com um `WHERE full_name = ...`**, porque
`full_name` está cifrado no banco. A busca funciona assim:

1. O termo digitado vira trigramas normalizados
2. Cada trigrama vira um HMAC com a chave da instalação
3. O SQL pergunta ao índice GIN quais pacientes contêm **todos** aqueles HMACs
4. Só os candidatos dessa lista curta são descriptografados e conferidos

Escrito em SQL explícito, isso é legível e auditável. Escrito sobre um ORM, seria uma
sequência de chamadas que **parecem** uma busca comum e escondem que a coluna é
cifrada — e o próximo mantenedor escreveria `Patient.objects.filter(full_name=...)`
achando que funciona.

### O tradeoff, dito com honestidade

Você escreve mais SQL à mão. Não há migrações automáticas — o schema é uma lista de
comandos idempotentes em `app/database.py::_schema_statements` (ver capítulo
[05](05-dados-e-persistencia.md)). Não há *lazy loading*, não há relacionamentos
mágicos.

Em troca: nenhuma consulta surpresa, nenhum N+1 invisível, e a segurança do dado fica
visível na mesma tela onde está a consulta.

---

## 5. Jinja no servidor — por que não React/Vue

Registrado em [`docs/tecnologias-e-versoes.md`](../tecnologias-e-versoes.md) §4. O
essencial:

Uma SPA exigiria uma **API pública ampla** — endpoints JSON para tudo que a tela
mostra. Cada endpoint é superfície de ataque a proteger, e cada um precisaria repetir
as checagens de permissão, unidade e reautenticação. Renderizando no servidor, essas
checagens acontecem **uma vez**, no mesmo lugar onde os dados são buscados.

Some-se a isso: sem cadeia de build front-end (npm, bundler, transpilação), a
implantação é copiar arquivos e rodar. Para uma equipe de TI, isso importa
mais do que interatividade rica.

O JavaScript existente é mínimo e específico: captura de foto por webcam, folha de
frequência e seleção de procedimentos. Todo ele é servido pelo blueprint `public.py`
como asset estático.

---

## 6. `unittest` — e por que a CI chama `pytest`

Você vai notar uma aparente contradição:

- O gate de validação manda rodar `python -m unittest discover -s tests`
- A CI (`.github/workflows/python-app.yml`) roda `pytest`

**Não é contradição.** Os testes são escritos com `unittest` da biblioteca padrão
(classes que herdam de `unittest.TestCase`), e o pytest **executa testes unittest
nativamente**. A CI usa pytest apenas pelo relatório melhor; o código de teste não
depende dele. Não há `pytest.ini` nem `conftest.py` — a descoberta padrão do pytest
já encontra `tests/`.

### Por que unittest e não pytest nos testes

`unittest` é biblioteca padrão: zero dependência para rodar a suíte. Para um sistema
que será mantido por equipe possivelmente pequena e que precisa rodar em máquina
local sem internet liberada, isso é vantagem real.

> **Racional inferido** — não há registro da escolha. A justificativa acima decorre de
> `requirements.txt` não conter framework de teste e de `requirements-dev.txt` trazer
> pytest apenas como ferramenta de execução.

### A decisão que realmente importa: sem mocks de banco

Os testes rodam contra **PostgreSQL real**, cada um em seu próprio schema isolado
(`app/database.py::_schema_name_for_path` deriva um nome de schema por hash do
caminho). Nada de banco em memória, nada de mock de repositório.

O custo é tempo: a suíte completa leva alguns minutos, conforme o ambiente. O ganho é que os
testes exercitam o SQL de verdade — índice GIN, índice parcial, trigger, advisory
lock. Um mock testaria a sua imaginação sobre o PostgreSQL, não o PostgreSQL.

Ver capítulo [07](07-testes-e-gate.md).

---

## 7. Waitress — por que não gunicorn

Registrado em [`docs/tecnologias-e-versoes.md`](../tecnologias-e-versoes.md) §4:
`gunicorn` depende de `fork()` e sinais POSIX, e **não roda nativamente no Windows**,
que era o alvo original.

Waitress é WSGI puro, multiplataforma, multi-thread, e suficiente para o volume. Não
serve TLS — isso é de propósito: TLS termina no proxy reverso.

---

## 8. Cifra em repouso — dois backends e por quê

Esta é a decisão mais consequente do sistema para a instalação, e vale entender a
sequência.

### O ponto de partida: DPAPI

No Windows, a **DPAPI** (*Data Protection API*) cifra dados com uma chave derivada da
conta de usuário ou da máquina, gerenciada pelo sistema operacional. Vantagem: não há
chave para o aplicativo guardar.

**Desvantagem que só aparece no dia do desastre:** um dump feito na máquina A é
indecifrável na máquina B. O backup fica amarrado ao hardware/conta de origem — o que
significa que o plano de recuperação depende da máquina original sobreviver, e um
plano assim não é um plano.

### A adição: envelope de software AES-256-GCM

Para permitir Linux/Docker e backups portáveis, foi adicionado um segundo backend: um
envelope AES-256-GCM com chave derivada de `APP_SECRET_KEY`
(`app/services/data_protection_envelope.py`). Quem tiver a chave restaura em qualquer
máquina.

### O mecanismo que faz os dois conviverem

Cada valor cifrado carrega o **marcador do backend que o produziu**:

```
enc:v2:dpapi:<base64>     ← cifrado com DPAPI
enc:v2:sw:<base64>        ← cifrado com o envelope de software
```

A escrita usa o backend ativo. **A leitura despacha pelo marcador do próprio valor.**
A recifragem no boot depende de conseguir decifrar o formato de origem. Para sair
de DPAPI, faça a migração enquanto a conta/máquina original ainda está disponível;
o marcador não substitui a chave nem torna um dump DPAPI portável para Linux.

Selecionado por `APP_ENCRYPTION_BACKEND`: `auto` (padrão — DPAPI no Windows, software
fora), `dpapi` (recusa subir fora do Windows) ou `software`.

Para backups portáveis, configure `APP_ENCRYPTION_BACKEND=software` e guarde a chave
em local seguro. Veja o [guia de operação](../runbook-operacao.md).

### O envelope v1 legado

Você vai encontrar em `data_protection_envelope.py` um formato `soft:v1` que usa
XOR-keystream com HMAC. Era a construção original — defensável, mas **cifra caseira**.
Foi substituída por AES-256-GCM (`soft:v2`), e o v1 sobrevive **apenas para
descriptografar blobs antigos**. Não escreva nada novo com ele.

---

## 9. `cryptography`, `pyotp`, `qrcode` — não reinventar primitivas

Três bibliotecas entram pelo mesmo princípio de não reimplementar problema resolvido:

- **`cryptography`** — AES-256-GCM auditado, com tag de integridade embutida (AEAD).
  Substituiu a cifra artesanal.
- **`pyotp`** — TOTP (RFC 6238) envolve HMAC, contadores por tempo e janela de
  tolerância. Erro sutil aqui não aparece em teste feliz e compromete o segundo fator.
- **`qrcode`** — gera o QR de provisionamento como **SVG inline**, evitando arrastar
  Pillow só para produzir uma imagem.

> **Atualizações:** a faixa e o lock devem ser auditados a cada atualização. Um
> mínimo de versão adotado anteriormente não comprova ausência de novas falhas.
> O workflow executa essa auditoria quando é disparado — ver capítulo
> [07](07-testes-e-gate.md).

---

## 10. Dataclasses puras como modelo de domínio

`app/models.py` define `Patient`, `User`, `Session`, `AuditLog`, `Unit`,
`AttendanceRecord` como **dataclasses com `slots=True`** — sem herança, sem
validação embutida, sem dependência de biblioteca.

Consequências práticas:

- Elas são **objetos de transporte**, não entidades ativas. Não têm método `save()`.
  Quem persiste é o repositório.
- `slots=True` impede criar atributo novo por engano (`patient.nome = "x"` levanta
  erro em vez de criar um campo fantasma).
- `frozen=True` em `Unit` e `RadiotherapyProcedure` marca o que é imutável.
- A validação vive nos **serviços**, não no modelo.

> **Racional inferido** — a escolha por dataclasses em vez de Pydantic não está
> registrada. A justificativa visível: Pydantic acrescentaria dependência e validação
> em tempo de construção, enquanto a validação aqui é de regra de negócio (o serviço
> precisa consultar o banco para saber se um CPF já existe) e não caberia no modelo.

---

## 11. `config.py` — configuração como constantes de módulo

Toda configuração é lida **uma vez, na importação de `app/config.py`**, e vira
constante de módulo:

```python
APP_ENCRYPT_DATA_AT_REST = _get_bool("APP_ENCRYPT_DATA_AT_REST", True)
SESSION_IDLE_MINUTES = _get_int("SESSION_IDLE_MINUTES", 15)
```

Isso tem duas consequências que você **precisa** conhecer:

1. **Mudar variável de ambiente não afeta um processo já rodando.** Reinicie.
2. **Em teste, alterar `os.environ` depois do import não muda nada.** É por isso que
   os testes fazem *patch* do atributo do módulo (`app.web_security.APP_REQUIRE_HTTPS`),
   e não da variável de ambiente. Ver capítulo [08](08-depuracao-e-armadilhas.md).

`resolve_biometric_provider` consulta a constante `APP_BIOMETRIC_PROVIDER` do módulo
`app.services.biometric` a cada chamada, permitindo patch nesse atributo em testes.
Isso não relê `os.environ` nem dispensa reiniciar o processo após mudar o ambiente.

---

## 12. Resumo — a tabela de decisões

| Decisão | Alternativa rejeitada | Motivo principal |
|---|---|---|
| Flask | Django | ORM e auth prontos atrapalhariam índice cego e MFA/reauth |
| Flask | FastAPI | Flask já atende ao HTML servido; troca de stack sem benefício demonstrado |
| Flask | Continuar sem framework | 23 mixins acoplados por MRO implícito |
| PostgreSQL | SQLite | GIN sobre array, índice UNIQUE parcial, triggers, concorrência |
| psycopg direto | SQLAlchemy/ORM | ORM esconderia que colunas são cifradas |
| Jinja no servidor | React/Vue | Evita API ampla; permissão checada num lugar só |
| `unittest` | pytest nos testes | Zero dependência para rodar a suíte |
| Postgres real nos testes | Mock / SQLite em memória | Testar o SQL de verdade, não a imaginação sobre ele |
| Waitress | gunicorn | gunicorn não roda nativamente no Windows |
| AES-256-GCM (`cryptography`) | Cifra XOR+HMAC caseira | Não escrever criptografia própria |
| Dois backends de cifra + marcador | Só DPAPI | Backup portável; DPAPI amarra ao hardware |
| Dataclasses | Pydantic | Validação é de negócio, não de construção |

---

**Próximo:** [03 — Anatomia do código](03-anatomia-do-codigo.md), o mapa de onde mora
cada coisa.
