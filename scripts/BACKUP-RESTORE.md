# Runbook — Backup e Restauração (PostgreSQL)

Procedimento operacional para backup e **restauração validada** do banco do
Presença Clínica. Um backup que nunca foi restaurado não é um backup confiável —
por isso este runbook inclui o passo de validação.

## O que entra (e o que NÃO entra) no backup

O dump cobre **apenas o banco PostgreSQL** (schema, dados, sequências, triggers da
trilha de auditoria). **Não inclui:**

- `APP_SECRET_KEY` / `data\app_secret.key` — chave do envelope de software.
- Contexto/escopo DPAPI (`APP_DATA_PROTECTION_CONTEXT`, `APP_DPAPI_SCOPE`).
- `exports/` — comprovantes de atendimento cifrados (`.brec`).

> ⚠️ Os campos sensíveis ficam cifrados no banco (`enc:v2:dpapi:...` ou `enc:v2:...`).
> **Restaurar o dump em outra máquina/usuário sem a mesma chave e contexto torna o
> PII indecifrável.** Guarde a chave e o `exports/` em cofres separados, com o mesmo
> ciclo de backup.

## Backup

```powershell
$env:PRESENCA_DATABASE_URL = "postgresql://user:senha@host:5432/presenca_clinica"
.\scripts\backup_postgres.ps1            # grava em backups\postgresql-<timestamp>\
```

Formato: SQL puro (`pg_dump --file`), restaurável com `psql`.

## Restauração

**Nunca restaure por cima do banco de produção.** Restaure em um banco novo e só
então promova/aponte a aplicação.

```powershell
$env:PGPASSWORD = "senha"
.\scripts\restore_postgres.ps1 `
    -BackupPath  backups\postgresql-20260529-020020 `
    -TargetDatabaseUrl "postgresql://postgres:senha@localhost:5432/restore_check" `
    -CreateTarget
```

- `-CreateTarget` cria o banco de destino antes de restaurar (falha se já existir).
- O restore roda com `ON_ERROR_STOP=1`: qualquer erro interrompe a execução; comandos anteriores podem já ter sido confirmados.

> Se a restauração falhar, o banco de destino pode estar parcialmente restaurado.
> Não o coloque em operação: refaça a recuperação em destino preparado e valide
> o resultado. `ON_ERROR_STOP` não envolve todo o dump em uma transação.


## Validação pós-restore (obrigatória)

Confirme estrutura e volume antes de confiar no backup:

```powershell
$env:PGPASSWORD = "senha"
$psql = "C:\Program Files\PostgreSQL\18\bin\psql.exe"
$url  = "postgresql://postgres:senha@localhost:5432/restore_check"

& $psql "--dbname=$url" -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';"
& $psql "--dbname=$url" -c "SELECT (SELECT count(*) FROM users) u, (SELECT count(*) FROM patients) p, (SELECT count(*) FROM audit_logs) a;"
```

Depois, com a aplicação apontando para o banco restaurado, valide a integridade
da trilha de auditoria (hash chain) via `AuditService.verify_chain()` antes de
colocar em uso. Por fim, descarte o banco de validação:

```powershell
& $psql "--dbname=postgresql://postgres:senha@localhost:5432/postgres" -c "DROP DATABASE restore_check;"
```

## Validado em

- **2026-05-31** — restore do backup `postgresql-20260529-020020` em banco descartável:
  11 tabelas em `public`, 74 registros de auditoria, 2403 atendimentos, `users`/`patients`
  íntegros. PostgreSQL 18.3.
