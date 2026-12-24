#!/usr/bin/env bash
# =============================================================================
# Backup do banco PostgreSQL do Presença Clínica (equivalente Bash do .ps1).
# =============================================================================
# Gera um dump SQL puro (pg_dump --file) restaurável com psql.
#
# IMPORTANTE: o dump cobre APENAS o banco PostgreSQL. NÃO inclui:
#   - APP_SECRET_KEY / data/app_secret.key (chave do envelope de software);
#   - exports/ (comprovantes de atendimento cifrados, .brec).
# Faça backup desses itens SEPARADAMENTE, no mesmo ciclo. Sem a mesma chave/
# contexto, os campos cifrados (enc:v2:...) não decifram após o restore.
#
# SEGURANÇA: a senha do banco NUNCA é passada na linha de comando (argv é
# visível em `ps`/`/proc/PID/cmdline`). O DSN é decomposto e os componentes
# vão para o ambiente (PGHOST/PGPORT/PGUSER/PGDATABASE) e PGPASSWORD — que o
# libpq lê e que NÃO é exposto a outros usuários (/proc/PID/environ é 0600).
# Além disso, `umask 077` garante dump e diretório legíveis só pelo dono.
#
# Uso:
#   PRESENCA_DATABASE_URL="postgresql://user:senha@host:5432/presenca_clinica" \
#     ./scripts/backup_postgres.sh [DIRETORIO_DE_BACKUP]
#
# DIRETORIO_DE_BACKUP é relativo à raiz do projeto (default: "backups").
# =============================================================================
set -euo pipefail

# Arquivos sensíveis: criados como 0600 e diretórios como 0700.
umask 077

BACKUP_ROOT="${1:-backups}"

# Exige o DSN de conexão via ambiente.
if [[ -z "${PRESENCA_DATABASE_URL:-}" ]]; then
    echo "PRESENCA_DATABASE_URL nao configurado." >&2
    exit 1
fi

# Localiza pg_dump no PATH.
if ! command -v pg_dump >/dev/null 2>&1; then
    echo "pg_dump nao encontrado no PATH." >&2
    exit 1
fi

# Resolve o interpretador Python (usado só para decompor o DSN com segurança).
PYTHON_BIN="$(command -v python3 || command -v python || true)"
if [[ -z "${PYTHON_BIN}" ]]; then
    echo "python3/python nao encontrado no PATH (necessario para ler o DSN)." >&2
    exit 1
fi

# Decompõe o DSN em variáveis de ambiente do libpq, SEM colocar a senha em argv.
# shellcheck disable=SC2046
eval "$(DSN="${PRESENCA_DATABASE_URL}" "${PYTHON_BIN}" - <<'PY'
import os, shlex, urllib.parse as up
p = up.urlsplit(os.environ["DSN"])
def emit(name, value):
    if value:
        print(f"export {name}={shlex.quote(value)}")
emit("PGHOST", p.hostname or "localhost")
emit("PGPORT", str(p.port or 5432))
emit("PGUSER", up.unquote(p.username) if p.username else "")
emit("PGPASSWORD", up.unquote(p.password) if p.password else "")
emit("PGDATABASE", up.unquote((p.path or "/").lstrip("/")))
PY
)"

# Raiz do projeto = diretório pai de scripts/.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
TARGET="${PROJECT_ROOT}/${BACKUP_ROOT}/postgresql-${TIMESTAMP}"
install -d -m 700 "${TARGET}"

DUMP_PATH="${TARGET}/backup_postgresql.sql"

# Dump SQL puro. Conexão vem do ambiente (PG*), sem URL/senha em argv.
# Falha aqui aborta o script (set -e).
pg_dump --file="${DUMP_PATH}"
chmod 600 "${DUMP_PATH}"

echo "${TARGET}"
echo "Backup inclui somente o dump PostgreSQL. Guarde APP_SECRET_KEY/data/app_secret.key e exports/ em cofres separados."
