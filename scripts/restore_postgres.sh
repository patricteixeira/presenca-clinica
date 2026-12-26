#!/usr/bin/env bash
# Prefira PRESENCA_RESTORE_URL injetada no processo para manter segredos fora do histórico.
set -euo pipefail
umask 077
path=""
extra=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --backup-path) path="$2"; shift 2 ;;
        --target-database-url) export PRESENCA_RESTORE_URL="$2"; shift 2 ;;
        --create-target) extra=(--create-target); shift ;;
        *) echo "Argumento desconhecido." >&2; exit 1 ;;
    esac
done
[[ -n "$path" ]] || { echo "Informe --backup-path." >&2; exit 1; }
script_dir="$(cd "$(dirname "$0")" && pwd)"
python_bin="$(command -v python3 || command -v python)"
"$python_bin" "$script_dir/postgres_transfer.py" restore "$path" "${extra[@]}"
