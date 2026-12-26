# 09 — Histórico de decisões

**Camada 3.** Este capítulo é para quem precisa entender **por que o sistema é assim** —
o autor recuperando contexto, ou um mantenedor avaliando se pode desfazer alguma coisa.

---

## Fontes

O código e os testes documentam o funcionamento atual. As justificativas
inferidas da implementação estão sinalizadas no texto.

## ADR-001 — Migração da camada web manual para Flask + Jinja

**Data:** concluída em 2026-05-29
**Estado:** implementada, protegida por teste
**Fonte:** [`docs/arquitetura.md`](../arquitetura.md) §2 e o teste arquitetural
`tests/test_architecture.py`, que existe para impedir a regressão

### Contexto

A camada web foi escrita à mão: servidor `wsgiref`, roteamento por comparação de
strings, HTML em f-strings e **cerca de 23 classes `Web*Mixin`** compostas por herança
múltipla.

O problema não era estético. Com 23 mixins numa cadeia de herança múltipla, quem decide
qual implementação vence é o *Method Resolution Order* do Python — e essa decisão fica
**implícita**. Acrescentar um mixin podia alterar silenciosamente o comportamento de
outro. Nenhuma mudança era localizável.

### Decisão

Migrar para Flask + Jinja pelo padrão *strangler*: substituir rota a rota, mantendo o
sistema funcionando durante toda a transição.

### Consequências

**Positivas.** Roteamento e templating testados por terceiros; blueprints por domínio;
hooks de requisição num lugar só; autoescape do Jinja como defesa nativa contra XSS.

**Negativas.** Dependência nova. Resíduos de nomenclatura que confundem quem chega:
os nomes `legacy_app` e `LEGACY_APP` ainda indicam o adaptador WSGI.

### Proteção

`tests/test_architecture.py` falha se qualquer `*Mixin` reaparecer no app. **É guardião
permanente, não teste de transição.** Se ele quebrar, o teste está certo.

### Alternativas rejeitadas

| Alternativa | Motivo da rejeição |
|---|---|
| Continuar sem framework, refatorando os mixins | Trocaria 23 mixins acoplados por N mixins acoplados; o problema é o MRO implícito, não a quantidade |
| Django | ORM e `contrib.auth` prontos seriam estorvo: o sistema precisa de SQL explícito (índice cego) e de um fluxo de auth com MFA, reauth por escopo e trilha encadeada |
| FastAPI | Flask já atende à renderização HTML e à carga prevista; a migração de stack não traz benefício demonstrado. FastAPI aceita funções síncronas e não obriga async em toda a cadeia |

> **Racional inferido** para a comparação com Django e FastAPI — não há registro de que
> tenham sido formalmente avaliados.

---

## ADR-002 — Migração de SQLite para PostgreSQL

**Estado:** implementada
**Fonte:** o schema atual. **A decisão não tem racional registrado.**

### Contexto

> **Racional inferido** — não há registro da decisão. O que segue foi derivado do que o
> schema atual usa com sintaxe e comportamento de PostgreSQL.

### Justificativa visível no código

O schema usa recursos e sintaxe de PostgreSQL; os testes precisam exercitá-los.
Nem todos os conceitos são exclusivos desse banco:

1. **Índice GIN sobre array** — `full_name_trigrams TEXT[]` com operador de containment
   (`@>`). É o que permite buscar por nome sem descriptografar a base.
2. **Índice UNIQUE parcial** (também existe em SQLite) — `CREATE UNIQUE INDEX ... WHERE document_id_lookup <> ''`,
   para unicidade de CPF ignorando registros sem documento.
3. **Triggers PL/pgSQL** — mantêm `audit_chain_state.revision`.

Além disso: `pg_advisory_xact_lock` para exclusão mútua de aplicação, e concorrência
real entre processos (SQLite trava o arquivo inteiro na escrita).

### Consequências

Dependência de servidor externo — a aplicação exige um servidor PostgreSQL.

**Cicatrizes no código**, que parecem inúteis e não são:

| Resíduo | Função |
|---|---|
| `CursorProxy.lastrowid` | SQLite expõe `lastrowid`; PostgreSQL não. O proxy acrescenta `RETURNING id` |
| `ConnectionProxy.commit()` vazio | Código herdado chamava `commit()`; hoje o contexto gerencia |
| `DATABASE_PATH` apontando para `.db` | Hoje é chave de identidade para resolver banco/schema, não arquivo |
| Timestamps como `TEXT` | Herança do SQLite, que não tem tipo de data |

---

## ADR-003 — Sem ORM: psycopg 3 com SQL explícito

**Estado:** implementada
**Fonte:** [`docs/tecnologias-e-versoes.md`](../tecnologias-e-versoes.md) §4

### Contexto

Quase todo campo de PII é cifrado no banco. A busca por nome, CPF e prontuário passa por
índices cegos (HMAC) e por um índice GIN de trigramas.

### Decisão

SQL escrito à mão nos repositórios.

### Justificativa

Um ORM **esconderia que a coluna é cifrada**. `Patient.objects.filter(full_name=...)`
parece uma busca comum e não funcionaria — e o próximo mantenedor escreveria isso
achando que sim. Com SQL explícito, a mecânica do índice cego fica visível na mesma tela
onde está a consulta.

### Consequências

Mais SQL manual; sem migrações automáticas (ver ADR-004); sem *lazy loading*. Em troca:
nenhuma consulta surpresa, nenhum N+1 invisível, e a segurança do dado visível.

---

## ADR-004 — Schema por DDL idempotente, sem ferramenta de migração

**Estado:** implementada
**Fonte:** nenhuma. **Racional inferido.**

> **Racional inferido** — não há registro da escolha. O que segue deriva do formato de
> `_schema_statements` e do perfil de implantação.

### Decisão

O schema é uma tupla de comandos DDL idempotentes (`CREATE TABLE IF NOT EXISTS`,
`ADD COLUMN IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`), reaplicada inteira a cada
`init_database()`.

### Justificativa derivada

Implantação em uma única instância, sem pipeline de release com versionamento de banco. Uma
ferramenta de migração acrescentaria uma dependência e um conceito que o TI teria de
aprender, para resolver um problema (coordenar versões de schema entre ambientes) que
este sistema não tem.

### Consequências

**Positiva.** Bootstrap e atualização são o mesmo caminho. Não existe estado de migração
para dessincronizar.

**Negativa, e importante.** `CREATE ... IF NOT EXISTS` **não altera** objeto existente.
Mudança destrutiva (renomear coluna, mudar tipo, remover) precisa ser escrita à mão e
tolerante a reexecução. Ver [receita 8.1](06-receitas-de-manutencao.md).

---

## ADR-005 — Cifra em repouso com dois backends e despacho por marcador

**Data:** backend de software adicionado em 2026-07
**Estado:** implementada
**Fonte:** comentários em `app/config.py`

### Contexto

O sistema começou com **DPAPI**, que cifra com chave gerenciada pelo Windows. Vantagem:
a aplicação não guarda chave.

**Desvantagem que só aparece no dia do desastre:** um dump feito na máquina A é
indecifrável na máquina B. O plano de recuperação passa a depender de a máquina original
sobreviver — e um plano assim não é um plano. Isso também **impedia** a implantação em
Linux/Docker.

### Decisão

Acrescentar um segundo backend — envelope **AES-256-GCM** com chave derivada de
`APP_SECRET_KEY` — e fazer a leitura despachar **pelo marcador gravado no próprio
valor**:

```
enc:v2:dpapi:<base64>
enc:v2:sw:<base64>
```

Escrita usa o backend ativo; leitura obedece ao marcador. Os migradores de boot
reencriptam gradualmente.

### Por que o despacho por marcador, e não uma migração de corte

Uma conversão de toda a base exige planejamento, backup e recuperação em caso de
falha. O marcador permite coexistência durante a transição, desde que as chaves,
o contexto e o ambiente capazes de ler cada valor permaneçam disponíveis. Converta
o legado DPAPI na origem antes de mudar de plataforma e teste a restauração.

### Consequências

Backups portáveis com o backend `software`. Em troca, a
`APP_SECRET_KEY` passa a ser crítica: perdê-la é perder os dados.

**Limitação assumida:** a chave **não é rotacionável** pelo desenho atual. Trocá-la
invalida dados cifrados, índices cegos e a cadeia de auditoria. Registrado em
[`docs/runbook-operacao.md`](../runbook-operacao.md) §1.

---

## ADR-006 — Envelope v1 (XOR+HMAC) substituído por AES-256-GCM

**Estado:** implementada; v1 mantido só para leitura
**Fonte:** docstring de `app/services/data_protection_envelope.py`

### Contexto

O envelope de software original usava XOR-keystream derivado de HMAC-SHA256, com tag
HMAC separada (*encrypt-then-MAC*). Defensável do ponto de vista criptográfico — mas
**cifra caseira**.

### Decisão

Adotar AES-256-GCM da biblioteca `cryptography` (AEAD, tag de integridade embutida,
implementação auditada). O v1 sobrevive **apenas para decifrar blobs antigos**.

### Justificativa

É diretriz do projeto: não escrever criptografia própria quando existe primitiva padrão
auditada. O risco de uma construção artesanal não é ela estar errada hoje — é ninguém
conseguir avaliar se está.

---

## ADR-007 — MFA obrigatório, sem auto-reset

**Estado:** implementada
**Fonte:** `app/blueprints/mfa.py` e `app/factory.py::_mfa_guard`

### Decisão

TOTP obrigatório para **todos** os papéis, integrado ao login. Sessão com senha validada
mas segundo fator pendente fica no estágio `mfa_pending`, **sem acesso às rotas de operação**, e
só alcança as rotas de MFA (mais `/logout` e assets).

Reset só por administrador, com reautenticação.

### Por que não há auto-reset

Um fluxo de "esqueci meu segundo fator" que o próprio usuário resolve é, na prática, um
**desvio do segundo fator**: quem controlar o canal de recuperação controla a conta. Em
sistema com dado sensível de saúde, isso anula o mecanismo.

O custo é operacional: quem perde o celular depende de um administrador. É custo
aceito conscientemente.

### Por que `/logout` é acessível em `mfa_pending`

Computador compartilhado de recepção: quem parou no segundo fator precisa conseguir sair
para o colega entrar. O handler de logout valida o CSRF da própria sessão pendente.

---

## ADR-008 — Reautenticação com escopo e alvo (A-05)

**Estado:** implementada
**Fonte:** comentários em `app/database.py` (coluna `reauth_target_id`)

### Contexto

Sessão legítima aberta e operador longe do balcão. RBAC não ajuda — o papel está certo.

### Decisão

Ação sensível exige senha de novo, e a liberação é estreita em **três** dimensões:
tempo (~10 min), escopo (`reauth_scope`) e **alvo** (`reauth_target_id`).

### Por que o alvo é o mais importante

Sem ele, reautenticar para remover um paciente liberaria remover **qualquer** paciente
durante a janela. O binding por id transforma "liberado para remover" em "liberado para
remover **este**".

A regra depende da operação: `receipts:view` usa o ID do registro e
`patients:remove` usa o ID do paciente. `users:manage` e `audit:view` são globais
e usam `0`. Não decidir o alvo apenas por ser leitura ou escrita.

Na remoção de paciente a reauth é ainda **de uso único**: queimada após sucesso.

---

## ADR-009 — Anonimização em vez de deleção

**Estado:** implementada
**Fonte:** `app/services/patient_service.py::remove_patient_from_system`

### Decisão

Remover paciente marca `is_active = false`, preenche `anonymized_at`, limpa PII e apaga
foto e template biométrico — **mas preserva o histórico de presença**.

### Justificativa

Preservar o registro de frequência permite consultar o histórico de um
atendimento após a remoção dos identificadores diretos. Os dados preservados
ainda exigem cuidado. Consulte [dados e privacidade](../dados-e-privacidade.md).

---

## ADR-010 — Provider biométrico plugável por configuração

**Data:** 2026-07
**Estado:** implementada
**Fonte:** docstring de `resolve_biometric_provider`

### Contexto

O provedor padrão é **simulado**. O contrato permite instalar um conector
para equipamento físico por configuração.

### Decisão

`APP_BIOMETRIC_PROVIDER="modulo:Classe"`. O fornecedor implementa o `Protocol`
`BiometricProvider` e aponta a variável.

O contrato é validado **no boot**: faltando `enroll`, `verify` ou `provider_name`, a
aplicação recusa subir com mensagem explícita — melhor que `AttributeError` no meio de
um cadastro de paciente.

Em `APP_ENV=production`, o servidor web **recusa** o simulador e a exceção de demonstração.

### Por que o guard de produção

Sem ele, uma instalação poderia ir a produção com verificação biométrica fictícia sem
que ninguém percebesse. A flag força a aceitação a ser **explícita e registrável**.

---

## ADR-011 — Guards de produção como padrão

**Estado:** implementada
**Fonte:** comentários em `app/config.py`

Quatro mecanismos seguem o mesmo desenho: comportamento seguro por padrão, desvio exigindo
variável explícita.

| Guard | Padrão | Desvio exige |
|---|---|---|
| Cifra em repouso | ligada | Recusada no servidor web em produção |
| Biometria simulada | recusada em produção | Recusada no servidor web em produção |
| Carga fictícia | somente em desenvolvimento ou teste | sem exceção para produção |
| Rota `/setup` | desligada em produção | `APP_SETUP_ENABLED=true` |

O padrão comum: **quem esquecer de configurar recebe o modo protegido.** O desvio existe
e é possível, mas deixa rastro — alguém teve de escrevê-lo.

O guard dos seeds tem motivo específico: a cadeia de auditoria tornaria os dados falsos
**permanentes** e indistinguíveis dos reais.

---

## ADR-012 — Segredo da instalação obrigatório (C-04)

**Estado:** implementada
**Fonte:** comentários em `patient_lookup_index.py` e `audit_integrity.py`

### Contexto

Três componentes tinham *fallback* com string fixa no código quando `APP_SECRET_KEY`
estava vazia. Esses valores eram iguais em todas as instalações.

Com um pepper público, **o índice cego vira reversível** por qualquer um que leia o
repositório (basta calcular o HMAC de cada CPF possível), e **a cadeia de auditoria vira
forjável**.

### Decisão

`PatientLookupIndex`, `AuditIntegrityService` e o envelope de software **recusam ser
construídos** com chave vazia.

### Justificativa

Degradação silenciosa para um modo inseguro é pior que falha ruidosa. Quem sobe o
sistema sem chave precisa saber disso no boot, não descobrir num incidente.

---

## ADR-013 — Sem mocks de banco nos testes

**Estado:** implementada
**Fonte:** [`docs/qualidade-e-testes.md`](../qualidade-e-testes.md)

### Decisão

Os testes que acessam o banco usam PostgreSQL real, com schema isolado derivado
por hash do caminho. Testes puros de formatação, configuração e contrato não
precisam de uma conexão para exercer sua lógica.

### Justificativa

A lógica crítica deste sistema **está no banco**: índice GIN de trigramas, índice UNIQUE
parcial, triggers de auditoria, advisory lock. Um mock testaria a imaginação do
desenvolvedor sobre o PostgreSQL, não o PostgreSQL.

### Consequências

A duração da suíte depende do ambiente e exige um banco de teste configurado. É o custo
assumido para que "verde" signifique alguma coisa.

---

## O que não desfazer sem entender o custo

| Item | Por quê |
|---|---|
| `tests/test_architecture.py` | Guardião contra o retorno dos mixins |
| `ConnectionProxy` / `CursorProxy` | Parecem mortos; sustentam todo `lastrowid` |
| Guards C-04 de segredo obrigatório | Reintroduzir fallback torna o índice cego reversível |
| Despacho de cifra por marcador | Permite identificar o formato; a migração exige acesso às chaves de origem |
| `reauth_target_id` | Sem ele, uma reauth libera qualquer alvo |
| Envelope v1 | Ainda decifra blobs antigos |
| Suíte contra Postgres real | Metade da lógica está no banco |
