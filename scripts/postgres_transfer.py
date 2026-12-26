"""Backup e restauração PostgreSQL com uma política para Windows e Linux."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

DUMP = "backup_postgresql.sql"
ROOT = Path(__file__).resolve().parents[1]
_ALLOWED_ENV = {"PATH", "SYSTEMROOT", "WINDIR", "APPDATA", "HOME", "TEMP", "TMP", "USERPROFILE", "LANG"}


def connection_environment(url: str, profile: str) -> dict[str, str]:
    """Valida a conexão antes de abrir um arquivo ou iniciar um processo."""
    if profile not in {"development", "test", "production"} or any(char.isspace() for char in url):
        raise ValueError("Ambiente ou URL inválida.")
    parts = urlsplit(url)
    if parts.scheme not in {"postgres", "postgresql"} or not parts.hostname or not parts.username or parts.fragment:
        raise ValueError("Conexão incompleta.")
    db = unquote(parts.path[1:])
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,62}", db) or parts.port == 0:
        raise ValueError("Banco ou porta inválida.")
    env = {key: value for key, value in os.environ.items() if key.upper() in _ALLOWED_ENV}
    env.update(PGHOST=parts.hostname, PGPORT=str(parts.port or 5432), PGDATABASE=db, PGUSER=unquote(parts.username))
    privileged = env["PGUSER"].strip().lower() in ("postgres", "root", "admin")
    if profile == "production" and (parts.password is not None or privileged):
        raise ValueError("A transferência exige uma conta dedicada por certificado e sem senha.")
    if parts.password:
        env["PGPASSWORD"] = unquote(parts.password)
    env.update(_transport(parts.query, parts.hostname, profile))
    return env


def _transport(query: str, host: str, profile: str) -> dict[str, str]:
    pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True, max_num_fields=7)
    options = dict(pairs)
    keys = {"sslmode", "sslrootcert", "sslcert", "sslkey", "sslcertmode", "gssencmode", "ssl_min_protocol_version"}
    if len(options) != len(pairs) or set(options) - keys:
        raise ValueError("Opções de transporte inválidas.")
    mode = options.get("sslmode", "prefer")
    local = host in {"localhost", "127.0.0.1", "::1"} and profile != "production"
    if mode != "verify-full" and not (local and mode in {"prefer", "disable", "require"}):
        raise ValueError("Use sslmode=verify-full.")
    result = {"PGSSLMODE": mode, "PGGSSENCMODE": "disable"}
    if profile == "production":
        _require_client_identity(options)
        result["PGREQUIREAUTH"] = "none"
    for key in ("sslrootcert", "sslcert", "sslkey", "sslcertmode"):
        if options.get(key):
            result["PG" + key.upper()] = options[key]
    result["PGSSLMINPROTOCOLVERSION"] = options.get("ssl_min_protocol_version", "TLSv1.2")
    return result


def _require_client_identity(options: dict[str, str]) -> None:
    if options.get("sslcertmode") != "require" or options.get("gssencmode") != "disable":
        raise ValueError("A transferência exige autenticação mútua TLS.")
    if not all(options.get(key, "").strip() for key in ("sslrootcert", "sslcert", "sslkey")):
        raise ValueError("Faltam materiais de autenticação do PostgreSQL.")
    if options.get("ssl_min_protocol_version", "TLSv1.2") not in ("TLSv1.2", "TLSv1.3"):
        raise ValueError("A conexão PostgreSQL exige no mínimo TLS 1.2.")


def _executable(name: str) -> str:
    path = shutil.which(name)
    if path:
        return path
    if os.name != "nt":
        raise RuntimeError("Cliente PostgreSQL ausente.")
    versions = Path(os.environ["ProgramFiles"]) / "PostgreSQL"
    candidates = sorted(versions.glob(f"*/bin/{name}.exe"), reverse=True)
    if not candidates:
        raise RuntimeError("Cliente PostgreSQL ausente.")
    return str(candidates[0])


def run_tool(name: str, args: list[str], env: dict[str, str]) -> str:
    result = subprocess.run(
        [_executable(name), "--no-password", *args], env=env, check=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    return result.stdout.strip()


def backup(folder: Path, env: dict[str, str]) -> None:
    """Publica o nome final somente se pg_dump concluir."""
    target = ROOT / folder / datetime.now().strftime("postgresql-%Y%m%d-%H%M%S-%f")
    target.mkdir(mode=0o700, parents=True)
    temporary = target / (DUMP + ".partial")
    run_tool("pg_dump", [f"--file={temporary}"], env)
    temporary.replace(target / DUMP)
    print(target)


def restore(path: Path, env: dict[str, str], create: bool) -> None:
    dump = path / DUMP if path.is_dir() else path
    if not dump.is_file() or not dump.stat().st_size or dump.name.endswith(".partial"):
        raise ValueError("Arquivo de backup inválido.")
    if create:
        run_tool("createdb", ["--maintenance-db=postgres", env["PGDATABASE"]], env)
    query = "SELECT COUNT(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace " \
            "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname !~ '^pg_'"
    if run_tool("psql", ["-X", "-At", "-c", query], env) != "0":
        raise RuntimeError("O banco de destino já contém objetos.")
    run_tool("psql", ["-X", "-1", "--set=ON_ERROR_STOP=1", "--quiet", f"--file={dump}"], env)
    print("Restauração concluída. Confira a trilha, a chave e os comprovantes antes de promover a base.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["backup", "restore"])
    parser.add_argument("path", type=Path)
    parser.add_argument("--create-target", action="store_true")
    args = parser.parse_args()
    key = "PRESENCA_DATABASE_URL" if args.operation == "backup" else "PRESENCA_RESTORE_URL"
    env = connection_environment(os.environ.get(key, ""), os.getenv("APP_ENV", "development").strip().lower())
    if args.operation == "backup":
        backup(args.path, env)
        return
    restore(args.path, env, args.create_target)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except (OSError, subprocess.CalledProcessError, ValueError, RuntimeError, KeyError):
        raise SystemExit("Operação interrompida. Verifique a conexão, o transporte, o cliente e o destino vazio.") from None
