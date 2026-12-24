# 05 — Dados e persistência

**Camada 2.** Como o banco é criado, como se altera o schema, como o dado é cifrado, e
como se busca por um valor que está cifrado.

Este capítulo tem a parte mais contraintuitiva do sistema: **quase todo campo de PII
está cifrado no banco, e mesmo assim a busca funciona.** Entender o mecanismo é
pré-requisito para não quebrá-lo.

---

## 1. Como o schema é criado — não há migrations

Não existe Alembic, Django migrations nem arquivo de versão. O schema é uma **tupla de
comandos DDL idempotentes** em `app/database.py::_schema_statements`, aplicada inteira a
cada `init_database()`.

Todo comando é escrito para poder rodar mil vezes sem efeito colateral:

```sql
CREATE TABLE IF NOT EXISTS patients ( ... )
ALTER TABLE patients ADD COLUMN IF NOT EXISTS cns TEXT NOT NULL DEFAULT ''
CREATE INDEX IF NOT EXISTS idx_patients_unit_id ON patients(unit_id)
DROP INDEX IF EXISTS idx_patients_full_name_lower
```

### Como isso funciona na prática

- Banco vazio → os `CREATE TABLE` criam tudo, os `ALTER` não fazem nada
- Banco antigo → os `CREATE TABLE` não fazem nada, os `ALTER` acrescentam o que falta

A ordem importa: a tabela precisa existir antes do `ALTER` que a modifica.

> **Racional inferido** — não há registro da escolha por DDL idempotente em vez de
> ferramenta de migração. A justificativa visível: a implantação prevista é uma
> instância única no ambiente de uso, sem pipeline de release com versionamento de banco, e
> uma ferramenta de migração exigiria que o TI aprendesse mais uma. O custo aparece em
> mudanças destrutivas (renomear coluna, mudar tipo), que precisam ser escritas à mão
> — ver a receita no capítulo [06](06-receitas-de-manutencao.md).

### Onde essa abordagem falha

`CREATE ... IF NOT EXISTS` **não altera** um objeto existente. Se você mudar a definição
de uma tabela já criada, o comando é ignorado silenciosamente em bancos antigos. Para
mudança destrutiva, escreva um `ALTER` explícito — e leia a seção 8.

---

## 2. As tabelas

| Tabela | Guarda |
|---|---|
| `patients` | Cadastro. Quase todo campo cifrado; mais os índices cegos |
| `attendance_records` | Presenças confirmadas |
| `radiotherapy_procedures` | Catálogo fixo de procedimentos (populado no boot) |
| `patient_radiotherapy_procedures` | Relação paciente ↔ procedimento |
| `units` | Unidades de atendimento (A-08) |
| `users` | Usuários e hash de senha |
| `user_mfa` | Segredo TOTP cifrado e códigos de backup com hash |
| `sessions` | Sessões, incluindo os campos de reautenticação |
| `audit_logs` | Trilha encadeada por hash |
| `audit_chain_state` | Contador de revisão (mantido por trigger) |
| `audit_runtime_state` | Impressão digital do segredo da trilha |
| `login_throttles` | Contagem de falhas e bloqueio de login |
| `setup_tokens` | Desafios curtos do bootstrap inicial |

### Detalhes do schema que não são óbvios

**Timestamps são `TEXT`, não `TIMESTAMP`.** Guardados como ISO-8601 UTC
(`2026-07-30T14:22:05Z`), normalizados por `auth_common::_as_timestamp`.

> **Racional inferido** — a escolha vem provavelmente da origem SQLite, que não tem tipo
> de data nativo. Manter `TEXT` evitou reescrever toda a camada na migração para
> PostgreSQL. O custo: comparação de data é comparação de string — funciona porque o
> formato ISO-8601 UTC ordena lexicograficamente, mas só enquanto **todo** valor tiver
> exatamente esse formato. É por isso que existe `migrate_temporal_storage`.

**Índices UNIQUE parciais** garantem unicidade de CPF e prontuário ignorando registros
sem o dado:

```sql
CREATE UNIQUE INDEX ... ON patients (document_id_lookup) WHERE document_id_lookup <> ''
```

Sem o `WHERE`, dois pacientes sem CPF colidiriam.

**`full_name_trigrams TEXT[]` com índice GIN** — o mecanismo de busca por nome
(seção 5).

**Triggers de auditoria** — três (`INSERT`, `UPDATE`, `DELETE`) chamando
`increment_audit_chain_revision()`.

---

## 3. Como se fala com o banco

### O contexto de conexão

```python
from app.database import get_connection

with get_connection() as connection:
    row = connection.execute(
        "SELECT id, full_name FROM patients WHERE id = %s",
        (patient_id,),
    ).fetchone()
```

**Você nunca chama `commit()`.** `get_connection` abre a transação e a confirma ao sair
do `with`. Se der exceção, faz rollback.

### `write_lock=True`

```python
with get_connection(write_lock=True) as connection:
    ...
```

Pega `pg_advisory_xact_lock(907712810)` — um lock de aplicação, liberado no fim da
transação. Use quando duas requisições simultâneas não podem executar o mesmo trecho
(por exemplo, o bootstrap do primeiro admin).

### Os proxies de compatibilidade

`ConnectionProxy.execute` detecta `INSERT INTO` nas tabelas principais sem `RETURNING`
e **acrescenta `RETURNING id`** automaticamente, preenchendo `CursorProxy.lastrowid`.

É compatibilidade com código herdado do SQLite. **Não remova sem verificar todos os
chamadores de `lastrowid`.**

---

## 4. Cifra em repouso — o mecanismo do marcador

**Onde:** `app/services/data_protection.py::DataProtector`.

### O formato

```
enc:v2:dpapi:<base64>    ← DPAPI (Windows)
enc:v2:sw:<base64>       ← envelope de software AES-256-GCM
```

### A regra de ouro

> **A escrita usa o backend ativo. A leitura despacha pelo marcador do próprio valor.**

O marcador permite identificar valores de backends diferentes na mesma base. A
leitura ainda exige o ambiente e as chaves de origem: DPAPI depende do Windows e
do escopo de conta/máquina usado na gravação; software depende do segredo e do
contexto. Antes de mudar de máquina ou para Linux, converta os dados DPAPI no
ambiente de origem e comprove a restauração. O marcador sozinho não torna o dado portável.

### O envelope de software

`app/services/data_protection_envelope.py`, formato v2:

```
marker(8) | nonce(12) | ciphertext+tag
```

- Chave AES-256 derivada de `APP_SECRET_KEY` + `context_label|purpose|scope`
- Nonce de 96 bits por operação (`os.urandom(12)`)
- O contexto entra como **AAD**: um blob cifrado para um propósito não decifra em outro

**O formato v1** (`soft:v1`, XOR-keystream + HMAC) existe **apenas para leitura** de
blobs antigos. Nunca escreva com ele.

### Consequência prática para quem faz manutenção

Se você adicionar um campo de PII, ele precisa ser cifrado na escrita e decifrado na
leitura **dentro do repositório**. Um campo cifrado:

- não pode ser usado em `WHERE campo = %s`
- não pode ser ordenado (`ORDER BY` do ciphertext não significa nada)
- não pode ser indexado de forma útil

> É exatamente por isso que o schema tem `DROP INDEX IF EXISTS idx_patients_full_name_lower`.
> Alguém criou um índice sobre `LOWER(full_name)` — inútil, porque `full_name` é
> ciphertext. O comando existe para dropá-lo em instâncias antigas (M-11).

---

## 5. Índice cego — buscar sem descriptografar

**Onde:** `app/services/patient_lookup_index.py`.

### Busca exata (CPF, prontuário)

Guarda-se, ao lado do valor cifrado, um **HMAC-SHA256 do valor normalizado**, chaveado
por `APP_SECRET_KEY`:

```python
document_lookup = HMAC(secret, "patient.document_id_lookup|" + normalizado)
```

Para buscar, calcula-se o mesmo HMAC do termo digitado e compara-se com a coluna
`document_id_lookup`. **O banco nunca vê o CPF em claro.**

O *namespace* no início (`patient.document_id_lookup|`) impede que o hash de um CPF
sirva de hash de prontuário — separa os domínios.

### Busca por nome — trigramas (M-03)

Nome exige busca parcial: quem digita "joao" precisa achar "João da Silva". HMAC do
valor inteiro não serve.

A solução:

1. **Normalizar** — minúsculas, sem acento, só alfanumérico: `"João da Silva"` → `"joaodasilva"`
2. **Fatiar em trigramas** — `joa`, `oao`, `aod`, `oda`, …
3. **HMAC de cada trigrama**, truncado em 16 caracteres
4. Guardar o conjunto em `full_name_trigrams TEXT[]`, com índice **GIN**

Para buscar, os trigramas do termo passam pelo mesmo processo, e o SQL usa
**containment**:

```sql
WHERE full_name_trigrams @> %s     -- todos os tokens do termo estão presentes
```

O GIN resolve isso em tempo de índice. Só os candidatos dessa lista curta são
descriptografados e conferidos — a diferença entre uma consulta e descriptografar a
base inteira.

**Termos com menos de 3 caracteres devolvem lista vazia**, recusando buscas amplas
demais que forçariam varredura.

### A regra que você não pode esquecer

> **A normalização usada ao gravar e ao buscar precisa ser idêntica.** Se você mudar
> `_normalize_name`, todos os trigramas gravados ficam inúteis e a busca por nome para
> de funcionar silenciosamente. Nesse caso é obrigatório reprocessar a base — veja
> `PatientStorageMigrator.migrate_name_trigrams`.

---

## 6. Migradores de boot

`app/services/patient_storage_migrator.py::PatientStorageMigrator` roda no
`initialize_runtime()` e corrige dado legado:

| Método | O que corrige |
|---|---|
| `migrate_temporal_storage` | Timestamps em formato antigo |
| `migrate_encrypted_storage` | Regrava blobs no formato criptográfico atual (é o que reencripta ao trocar de backend) |
| `migrate_search_storage` | Reconstrói os índices cegos de CPF e prontuário |
| `migrate_name_trigrams` | Popula `full_name_trigrams` para pacientes ativos com índice vazio |

São **idempotentes** e checam antes de reescrever — rodar de novo não custa caro.

`app/services/attendance_receipts.py::normalize_stored_receipt_path` faz o equivalente
para comprovantes: migra os antigos em texto puro para o formato cifrado `.brec`.

---

## 7. Comprovantes cifrados em disco

Os comprovantes de presença ficam em `exports/`, organizados por pasta diária, e são
**cifrados em repouso** com o mesmo `DataProtector`.

`GET /receipts/<id>.txt` decifra na hora, e exige `receipts:view` **mais**
reautenticação vinculada ao id do registro.

> **Backup:** o dump do PostgreSQL **não inclui** `exports/` nem a chave de cifra. Os
> três precisam de backup separado, e a chave precisa estar guardada em local diferente
> do dump — senão o backup carrega o cadeado e a chave juntos. Ver
> [`docs/runbook-operacao.md`](../runbook-operacao.md) §2.

---

## 8. Alterar o schema — o procedimento

1. **Acrescente o comando** em `app/database.py::_schema_statements`, na posição certa
   (depois do `CREATE TABLE` da tabela afetada).
2. **Use a forma idempotente** — `ADD COLUMN IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`.
3. **Se o campo for PII**, decida a cifra: cifrar no repositório e, se precisar ser
   buscável, criar também o índice cego.
4. **Atualize a dataclass** em `app/models.py`.
5. **Atualize o repositório** — `SELECT`, `INSERT`, `UPDATE` e o mapeamento linha → objeto.
6. **Se houver dado antigo a corrigir**, acrescente um migrador (siga o padrão de
   `patient_storage_migrator.py`) e chame-o em `initialize_runtime()`.
7. **Escreva o teste** em `tests/test_postgres_migration.py`.

### Mudanças destrutivas

Renomear coluna, mudar tipo ou remover coluna **não** são cobertos por
`IF NOT EXISTS`. Nesses casos:

- Escreva o `ALTER` explícito, ciente de que ele roda em todo boot — então precisa ser
  condicional (consulte `information_schema.columns` antes) ou tolerante a erro
- **Faça backup antes** e teste o restore — procedimento em
  [`scripts/BACKUP-RESTORE.md`](../../scripts/BACKUP-RESTORE.md)
- Prefira a estratégia aditiva: crie a coluna nova, migre, e só depois remova a antiga
  em uma versão posterior

---

## 9. Isolamento de banco nos testes

`app/database.py::_resolve_target` decide para onde a conexão vai:

- Caminho igual a `DATABASE_PATH` → banco de runtime (`PRESENCA_DATABASE_URL`), schema `public`
- Caminho diferente **e** `APP_TEST_DATABASE_URL` definida → banco de teste, schema
  derivado por `_schema_name_for_path` (SHA-256 do caminho, prefixo `pc_`)

Cada teste ganha seu próprio schema e o derruba no fim. É por isso que a suíte roda
contra PostgreSQL real sem os testes interferirem uns nos outros.

> **`drop_database_schema` recusa apagar o schema `public`.** É a trava que impede um
> teste mal configurado de destruir o banco de desenvolvimento. Mesmo assim: **nunca
> aponte `APP_TEST_DATABASE_URL` para o banco de desenvolvimento.**

---

## 10. Armadilhas deste capítulo

| Armadilha | Consequência |
|---|---|
| `WHERE full_name = %s` | Nunca casa: a coluna é ciphertext |
| `ORDER BY` em campo cifrado | Ordena ciphertext — resultado aleatório |
| Criar índice em campo cifrado | Inútil (foi o M-11) |
| Mudar `_normalize_name` sem reprocessar | Busca por nome para de funcionar sem erro |
| Remover `ConnectionProxy` | Quebra todo `lastrowid` |
| Chamar `commit()` manualmente | Inofensivo (é no-op), mas confunde |
| `APP_TEST_DATABASE_URL` = banco de dev | Os testes derrubam seu schema |
| Backup do banco sem a chave | Dump indecifrável |

---

**Próximo:** [06 — Receitas de manutenção](06-receitas-de-manutencao.md), com o passo a
passo de alterações reais.
