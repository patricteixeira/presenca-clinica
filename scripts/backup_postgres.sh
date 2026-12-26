#!/usr/bin/env bash
# Recebe PRESENCA_DATABASE_URL no ambiente do processo.
set -euo pipefail
umask 077
script_dir="$(cd "$(dirname "$0")" && pwd)"
python_bin="$(command -v python3 || command -v python)"
"$python_bin" "$script_dir/postgres_transfer.py" backup "${1:-backups}"
echo "Proteja o dump, a chave e os comprovantes em cópias separadas."
