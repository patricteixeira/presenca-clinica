#!/usr/bin/env bash
# =============================================================================
# Restauração validada de um backup PostgreSQL (equivalente Bash do .ps1).
# =============================================================================
# O backup é um dump SQL puro (pg_dump --file). A restauração roda via psql com
# ON_ERROR_STOP=1 interrompe em erro; comandos anteriores podem estar confirmados.
# Refaça e valide o destino parcial antes do uso. Use --create-target para criar o banco —
# recomendado para validar em banco descartável, NUNCA por cima da produção.
#
# SEGURANÇA: a senha do banco NUNCA vai na linha de comando (argv é visível em
# `ps`). O DSN de destino é decomposto e seus componentes vão para o ambiente
# (PGHOST/PGPORT/PGUSER/PGDATABASE) e PGPASSWORD, lidos pelo libpq.
#
# Uso:
#   ./scripts/restore_postgres.sh \
#       --backup-path backups/postgresql-20260529-020020 \
#       --target-database-url "postgresql://postgres:senha@localhost:5432/restore_check" \
#       [--create-target]
#
# --backup-path  : pasta postgresql-<timestamp> OU o arquivo .sql diretamente.
# --target-database-url : URL do banco de DESTINO.
# --create-target : cria o banco de destino antes de restaurar (falha se existir).
#
# Lembrete: o dump NAO inclui APP_SECRET_KEY/data/app_secret.key nem exports/.
# Sem a mesma chave/contexto, os campos cifrados (enc:v2:...) nao decifram.
# =============================================================================
set -euo pipefail

BACKUP_PATH=""
TARGET_DATABASE_URL=""
CREATE_TARGET=0

# Parsing simples de argumentos nomeados.
while [[ $# -gt 0 ]]; do
    case "$1" in
        --backup-path)
            BACKUP_PATH="${2:-}"; shift 2 ;;
        --target-database-url)
            TARGET_DATABASE_URL="${2:-}"; shift 2 ;;
        --create-target)
            CREATE_TARGET=1; shift ;;
        *)
            echo "Argumento desconhecido: $1" >&2
            exit 1 ;;
    esac
done

if [[ -z "${BACKUP_PATH}" ]]; then
    echo "--backup-path e obrigatorio." >&2
    exit 1
fi
if [[ -z "${TARGET_DATABASE_URL}" ]]; then
    echo "--target-database-url e obrigatorio." >&2
    exit 1
fi

# Resolve o arquivo .sql: aceita a pasta do backup ou o arquivo diretamente.
if [[ -d "${BACKUP_PATH}" ]]; then
    DUMP_PATH="${BACKUP_PATH}/backup_postgresql.sql"
else
    DUMP_PATH="${BACKUP_PATH}"
fi
if [[ ! -f "${DUMP_PATH}" ]]; then
    echo "Dump nao encontrado em: ${DUMP_PATH}" >&2
    exit 1
fi

# Ferramentas necessárias.
if ! command -v psql >/dev/null 2>&1; then
    echo "psql nao encontrado no PATH." >&2
    exit 1
fi

PYTHON_BIN="$(command -v python3 || command -v python || true)"
if [[ -z "${PYTHON_BIN}" ]]; then
    echo "python3/python nao encontrado no PATH (necessario para ler o DSN)." >&2
    exit 1
fi

# Decompõe o DSN de destino em variáveis do libpq (sem senha em argv).
# PGDATABASE aponta para o banco de destino; createdb usa maintenance-db=postgres.
# shellcheck disable=SC2046
eval "$(DSN="${TARGET_DATABASE_URL}" "${PYTHON_BIN}" - <<'PY'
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

if [[ "${CREATE_TARGET}" -eq 1 ]]; then
    if ! command -v createdb >/dev/null 2>&1; then
        echo "createdb nao encontrado no PATH." >&2
        exit 1
    fi
    if [[ -z "${PGDATABASE:-}" ]]; then
        echo "URL de destino sem nome de banco." >&2
        exit 1
    fi
    echo "Criando banco de destino '${PGDATABASE}'..."
    # Nome do banco (não é segredo) como argumento; conexão de manutenção e
    # credenciais vêm do ambiente. maintenance-db=postgres não expõe senha.
    createdb --maintenance-db=postgres "${PGDATABASE}"
fi

echo "Restaurando ${DUMP_PATH} em ${PGDATABASE:-<destino>} ..."
# Conexão vem do ambiente (PG*); nenhuma URL/senha em argv.
psql --set=ON_ERROR_STOP=1 --quiet --file="${DUMP_PATH}"

echo "Restore concluido com sucesso."
echo "Lembre-se: o dump NAO inclui APP_SECRET_KEY/data/app_secret.key nem exports/."
echo "Sem a mesma chave/contexto, os campos cifrados (enc:v2:...) nao decifram."
