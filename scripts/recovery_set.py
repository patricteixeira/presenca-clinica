"""Cópia coordenada de banco e comprovantes. Executar fora do processo web."""

import argparse
from contextlib import contextmanager
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import time

import psycopg
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from scripts.postgres_transfer import ROOT, connection_environment, _executable


def _connect(env):
    mapping = {"PGDATABASE": "dbname", "PGSSLMINPROTOCOLVERSION": "ssl_min_protocol_version",
               "PGREQUIREAUTH": "require_auth"}
    params = {mapping.get(k, k[2:].lower()): v for k, v in env.items() if k.startswith("PG")}
    return psycopg.connect(**params, connect_timeout=10, autocommit=True)


@contextmanager
def _freeze(env):
    with _connect(env) as db:
        db.execute("SET lock_timeout = '10s'")
        db.execute("SELECT pg_advisory_lock(842130, 1)")
        yield db


@contextmanager
def _dump(env):
    args = [_executable("pg_dump"), "--no-password", "--format=custom", "--no-acl"]
    with subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process:
        yield process.stdout
        if process.wait():
            raise RuntimeError("Falha na geração do dump.")


def _linked(path):
    return path.is_symlink() or path.is_junction()


def _separate(package: Path, volume: Path):
    if not package.is_absolute() or not volume.is_absolute() or _linked(volume) or _linked(package):
        raise ValueError("Caminhos absolutos e sem links são obrigatórios.")
    root, files = package.resolve(), volume.resolve()
    if root.is_relative_to(ROOT) or root.is_relative_to(files) or files.is_relative_to(root):
        raise ValueError("Destino sobreposto ou dentro do projeto.")


def _receipt(path: Path) -> bytes:
    if _linked(path) or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("Referência imprópria no volume.")
    if not re.fullmatch(r"presenca_[0-9]{8,10}\.brec", path.name):
        raise ValueError("Material pendente ou desconhecido no volume.")
    with path.open("rb") as stream:
        data = stream.read(262145)
    if len(data) > 262144 or not data.startswith(b"enc:v2:dpapi:"):
        raise ValueError("Comprovante fora da política.")
    return data


def _copy_day(folder, target, digest):
    if _linked(folder) or not folder.is_dir() or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", folder.name):
        raise ValueError("Diretório inesperado no acervo.")
    if target:
        (target / folder.name).mkdir(mode=0o700)
    count = 0
    for path in sorted(folder.iterdir(), key=lambda p: p.name):
        _copy_one(path, target, digest)
        count += 1
    return count


def _copy_one(path, target, digest):
    data = _receipt(path)
    relative = Path(path.parent.name) / path.name
    digest.update(relative.as_posix().encode("ascii") + b"\0" + hashlib.sha256(data).digest())
    if target:
        (target / relative).write_bytes(data)


def _receipts(volume: Path, target: Path | None):
    if _linked(volume) or not volume.is_dir():
        raise ValueError("Volume indisponível.")
    if target:
        target.mkdir(mode=0o700)
    digest = hashlib.sha256()
    count = sum(_copy_day(folder, target, digest) for folder in sorted(volume.iterdir(), key=lambda p: p.name))
    return {"receipts": count, "sha256": digest.hexdigest()}


def _encrypt(source, output, key, manifest):
    nonce = secrets.token_bytes(12)
    cipher = Cipher(algorithms.AES256(key), modes.GCM(nonce)).encryptor()
    cipher.authenticate_additional_data(manifest)
    output.write(nonce)
    while block := source.read(1024 * 1024):
        output.write(cipher.update(block))
    output.write(cipher.finalize() + cipher.tag)
    if output.tell() <= 28:
        raise ValueError("Dump vazio.")


def _decrypt(source, destination, key, manifest):
    remaining = source.seek(0, 2) - 28
    if remaining <= 0:
        raise ValueError("Dump incompleto.")
    source.seek(-16, 2)
    tag = source.read(16)
    source.seek(0)
    cipher = Cipher(algorithms.AES256(key), modes.GCM(source.read(12), tag)).decryptor()
    cipher.authenticate_additional_data(manifest)
    _stream(source, destination, cipher, remaining)
    try:
        cipher.finalize()
    except InvalidTag:
        raise ValueError("A autenticação da cópia falhou.") from None


def _stream(source, destination, cipher, size):
    while size:
        block = source.read(min(size, 1024 * 1024))
        if not block:
            raise ValueError("Dump truncado.")
        plain = cipher.update(block)
        if destination:
            destination.write(plain)
        size -= len(block)


def _require_attendance_ids(db, folder, count):
    rows = db.execute("SELECT a.id FROM public.attendance_records a "
                      "JOIN public.patients p ON p.id = a.patient_id WHERE p.is_active")
    expected = {f"presenca_{row[0]:08d}.brec" for row in rows}
    if count != len(expected) or expected != {path.name for path in folder.glob("*/*.brec")}:
        raise ValueError("O volume não corresponde às presenças ativas.")


def backup_set(root: Path, volume: Path, env: dict, key: bytes) -> Path:
    _separate(root, volume)
    stage = Path(tempfile.mkdtemp(prefix=".incompleto-", dir=root))
    with _freeze(env) as db:
        now = datetime.now(UTC)
        report = _receipts(volume, stage / "receipts")
        _require_attendance_ids(db, stage / "receipts", report["receipts"])
        report.update(version=1, source=env["PGDATABASE"], created=now.isoformat())
        _save_dump(stage, env, key, json.dumps(report, sort_keys=True).encode("ascii"))
    verify_set(stage, key)
    return stage.rename(root / now.strftime("backup-%Y%m%dT%H%M%S%fZ"))


def _save_dump(stage, env, key, manifest):
    (stage / "manifest.json").write_bytes(manifest)
    with _dump(env) as source, (stage / "database.enc").open("xb") as output:
        _encrypt(source, output, key, manifest)
        output.flush()
        os.fsync(output.fileno())


def _package_files(package):
    if not package.is_absolute() or _linked(package) or package.resolve().is_relative_to(ROOT):
        raise ValueError("Origem de recuperação inválida.")
    if {p.name for p in package.iterdir()} != {"manifest.json", "database.enc", "receipts"}:
        raise ValueError("Conteúdo inesperado na cópia.")
    for name in ("manifest.json", "database.enc"):
        if _linked(package / name) or not (package / name).is_file():
            raise ValueError("Arquivo de cópia inválido.")


def verify_set(package: Path, key: bytes, *, output=None, volume=None) -> dict:
    _package_files(package)
    with (package / "manifest.json").open("rb") as meta:
        manifest = meta.read(4097)
    if len(manifest) > 4096:
        raise ValueError("Manifesto acima do limite.")
    with (package / "database.enc").open("rb") as source:
        _decrypt(source, output, key, manifest)
    report = json.loads(manifest)
    actual = _receipts(package / "receipts", volume)
    if report["version"] != 1 or any(report[k] != v for k, v in actual.items()):
        raise ValueError("O acervo diverge da cópia.")
    return report


def _restore_database(env, data):
    with _connect(env) as db:
        row = db.execute("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                         "WHERE n.nspname <> 'information_schema' AND n.nspname !~ '^pg_'").fetchone()
        if not row or row[0]:
            raise ValueError("Use uma base vazia de recuperação.")
        _import_dump(env, data)
        _clear_access(db)


def _import_dump(env, data):
    args = [_executable("pg_restore"), "--no-password", "--no-owner", "--no-acl", "--single-transaction",
            "--exit-on-error", "--dbname", env["PGDATABASE"]]
    subprocess.run(args, env=env, check=True, stdin=data, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _clear_access(db):
    with db.transaction():
        db.execute("DELETE FROM public.sessions")
        db.execute("DELETE FROM public.pending_approvals")
        db.execute("DELETE FROM public.setup_tokens")
        db.execute("UPDATE public.users SET reset_until = NULL WHERE reset_until IS NOT NULL")


def restore_set(package: Path, volume: Path, env: dict, key: bytes) -> dict:
    _separate(package, volume)
    if volume.exists():
        raise ValueError("O novo volume já existe.")
    stage = Path(tempfile.mkdtemp(prefix=".recuperacao-", dir=volume.parent))
    with tempfile.TemporaryFile(dir=stage) as output:
        report = verify_set(package, key, output=output, volume=stage / "receipts")
        _restore_checked(report, env, output)
    (stage / "receipts").rename(volume)
    stage.rmdir()
    return report


def _restore_checked(report, env, output):
    if report["source"] == env["PGDATABASE"]:
        raise ValueError("O nome da base de ensaio deve ser diferente da origem.")
    output.seek(0)
    _restore_database(env, output)


def _execute(args):
    raw = os.getenv("APP_BACKUP_KEY", "")
    if os.getenv("APP_SECRET_KEY") or os.getenv("APP_SECRET_KEY_FILE"):
        raise ValueError("Separe as chaves do serviço e da cópia.")
    if not re.fullmatch("[a-fA-F0-9]{64}", raw) or len(set(bytes.fromhex(raw))) < 16:
        raise ValueError("Chave da cópia ausente ou inválida.")
    key = bytes.fromhex(raw)
    if args.action == "verify":
        return verify_set(args.path, key)
    variable = "PRESENCA_DATABASE_URL" if args.action == "backup" else "PRESENCA_RESTORE_URL"
    env = connection_environment(os.environ[variable], os.getenv("APP_ENV", "development").strip().lower())
    if args.action == "backup":
        return backup_set(args.path, args.volume, env, key)
    return restore_set(args.path, args.volume, env, key)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "verify", "restore"))
    parser.add_argument("path", type=Path)
    parser.add_argument("--volume", type=Path)
    args = parser.parse_args()
    if (args.action == "verify") != (args.volume is None):
        parser.error("Informe --volume somente nas operações backup e restore.")
    started = time.monotonic()
    try:
        result = _execute(args)
    except Exception:
        print(json.dumps({"operacao": args.action, "sucesso": False}))
        return 1
    detail = {"pasta": result.name} if isinstance(result, Path) else {"comprovantes": result["receipts"]}
    print(json.dumps({"operacao": args.action, "sucesso": True, "segundos": round(time.monotonic() - started, 3), **detail}))
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    raise SystemExit(main())
