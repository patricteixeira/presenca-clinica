from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import DATABASE_PATH, DEV_FALLBACK_SECRET_KEY
from app.database import get_connection, init_database
from app.services.audit_integrity import AuditIntegrityService


TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "patients": (
        "id",
        "full_name",
        "document_id",
        "document_id_lookup",
        "medical_record",
        "medical_record_lookup",
        "attendance",
        "city",
        "district",
        "state",
        "doctor",
        "bed",
        "appointment_datetime",
        "same_registration",
        "cns",
        "sex",
        "marital_status",
        "apac_number",
        "apac_validity",
        "birth_date",
        "phone",
        "notes",
        "biometric_template",
        "photo_data",
        "created_at",
        "updated_at",
        "is_active",
        "anonymized_at",
    ),
    "radiotherapy_procedures": ("code", "name", "display_order"),
    "patient_radiotherapy_procedures": (
        "patient_id",
        "procedure_code",
        "position",
        "linked_at",
    ),
    "attendance_records": (
        "id",
        "patient_id",
        "check_in_at",
        "biometric_score",
        "biometric_mode",
        "status",
        "exported_file",
        "notes",
    ),
    "users": (
        "id",
        "username",
        "password_hash",
        "role",
        "is_active",
        "created_at",
        "updated_at",
    ),
    "sessions": (
        "id",
        "user_id",
        "token_digest",
        "csrf_token",
        "created_at",
        "last_seen_at",
        "expires_at",
        "auth_stage",
        "reauthenticated_at",
        "reauthenticated_until",
        "reauth_scope",
        "reauth_reason_hash",
    ),
    "login_throttles": (
        "scope_type",
        "scope_key",
        "failure_count",
        "first_failed_at",
        "last_failed_at",
        "locked_until",
    ),
    "setup_tokens": ("token_id", "source_hash", "expires_at", "created_at"),
    "audit_runtime_state": ("id", "secret_fingerprint"),
    "audit_logs": (
        "id",
        "actor_user_id",
        "action",
        "entity_type",
        "entity_id",
        "status",
        "route",
        "source_hash",
        "metadata_json",
        "created_at",
        "prev_hash",
        "event_hash",
    ),
    "audit_chain_state": ("id", "revision"),
}

DEFAULTS: dict[str, object] = {
    "document_id_lookup": "",
    "medical_record": "",
    "medical_record_lookup": "",
    "attendance": "",
    "city": "",
    "district": "",
    "state": "",
    "doctor": "",
    "bed": "",
    "appointment_datetime": "",
    "same_registration": "",
    "cns": "",
    "sex": "",
    "marital_status": "",
    "apac_number": "",
    "apac_validity": "",
    "photo_data": "",
    "is_active": True,
    "anonymized_at": "",
    "auth_stage": "active",
    "reauthenticated_at": "",
    "reauthenticated_until": "",
    "reauth_scope": "",
    "reauth_reason_hash": "",
    "entity_type": "",
    "route": "",
    "source_hash": "",
    "metadata_json": "{}",
    "prev_hash": "",
    "event_hash": "",
    "secret_fingerprint": "",
    "revision": 0,
}

MIGRATION_ORDER = (
    "patients",
    "radiotherapy_procedures",
    "patient_radiotherapy_procedures",
    "attendance_records",
    "users",
    "sessions",
    "login_throttles",
    "setup_tokens",
    "audit_runtime_state",
    "audit_logs",
    "audit_chain_state",
)

TRUNCATE_ORDER = (
    "audit_logs",
    "sessions",
    "login_throttles",
    "setup_tokens",
    "attendance_records",
    "patient_radiotherapy_procedures",
    "radiotherapy_procedures",
    "patients",
    "users",
    "audit_chain_state",
    "audit_runtime_state",
)

IDENTITY_TABLES = (
    "patients",
    "attendance_records",
    "users",
    "sessions",
    "audit_logs",
)


def migrate_sqlite_to_postgres(
    sqlite_path: Path = DATABASE_PATH,
    *,
    database_path: Path = DATABASE_PATH,
    secret_key: str = DEV_FALLBACK_SECRET_KEY,
) -> dict[str, int]:
    """Migra todas as tabelas conhecidas do SQLite legado para PostgreSQL."""
    if not sqlite_path.exists():
        raise FileNotFoundError(f"SQLite não encontrado: {sqlite_path}")

    init_database(database_path=database_path)
    with sqlite3.connect(sqlite_path) as sqlite_connection:
        sqlite_connection.row_factory = sqlite3.Row
        source_rows = {
            table_name: _read_sqlite_rows(sqlite_connection, table_name, columns)
            for table_name, columns in TABLE_COLUMNS.items()
        }

    with get_connection(database_path=database_path) as pg_connection:
        pg_connection.execute(
            "TRUNCATE TABLE " + ", ".join(TRUNCATE_ORDER) + " RESTART IDENTITY CASCADE"
        )
        for table_name in MIGRATION_ORDER:
            _insert_rows(pg_connection, table_name, TABLE_COLUMNS[table_name], source_rows[table_name])
        for table_name in IDENTITY_TABLES:
            _reset_identity(pg_connection, table_name)

    counts = _validate_counts(source_rows, database_path=database_path)
    _validate_audit_chain(database_path=database_path, secret_key=secret_key)
    return counts


def _read_sqlite_rows(
    connection: sqlite3.Connection,
    table_name: str,
    columns: tuple[str, ...],
) -> list[tuple[object, ...]]:
    if not _sqlite_table_exists(connection, table_name):
        return []
    known_columns = {
        row["name"]
        for row in connection.execute(f"PRAGMA table_info({table_name})").fetchall()
    }
    selected_columns = [column for column in columns if column in known_columns]
    if not selected_columns:
        return []
    rows = connection.execute(
        f"SELECT {', '.join(selected_columns)} FROM {table_name} ORDER BY rowid"
    ).fetchall()
    migrated_rows: list[tuple[object, ...]] = []
    for row in rows:
        values: list[object] = []
        for column in columns:
            value = row[column] if column in known_columns else DEFAULTS.get(column, "")
            if column == "is_active":
                value = bool(value)
            values.append(value)
        migrated_rows.append(tuple(values))
    return migrated_rows


def _sqlite_table_exists(connection: sqlite3.Connection, table_name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _insert_rows(
    connection,
    table_name: str,
    columns: tuple[str, ...],
    rows: list[tuple[object, ...]],
) -> None:
    if not rows:
        return
    placeholders = ", ".join("%s" for _ in columns)
    connection.executemany(
        f"INSERT INTO {table_name} ({', '.join(columns)}) VALUES ({placeholders})",
        rows,
    )


def _reset_identity(connection, table_name: str) -> None:
    connection.execute(
        f"""
        SELECT setval(
            pg_get_serial_sequence('{table_name}', 'id'),
            COALESCE((SELECT MAX(id) FROM {table_name}), 1),
            (SELECT COUNT(*) FROM {table_name}) > 0
        )
        """
    )


def _validate_counts(
    source_rows: dict[str, list[tuple[object, ...]]],
    *,
    database_path: Path,
) -> dict[str, int]:
    counts: dict[str, int] = {}
    with get_connection(database_path=database_path) as connection:
        for table_name, rows in source_rows.items():
            row = connection.execute(f"SELECT COUNT(*) AS total FROM {table_name}").fetchone()
            actual = int(row["total"]) if row else 0
            expected = len(rows)
            if actual != expected:
                raise RuntimeError(
                    f"Contagem divergente em {table_name}: origem={expected}, postgres={actual}"
                )
            counts[table_name] = actual
    return counts


def _validate_audit_chain(*, database_path: Path, secret_key: str) -> None:
    with get_connection(database_path=database_path) as connection:
        rows = connection.execute("SELECT * FROM audit_logs ORDER BY id ASC").fetchall()
    if rows and not AuditIntegrityService(secret_key=secret_key).verify_rows(rows):
        raise RuntimeError("Cadeia de auditoria inválida após a migração.")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Migra SQLite legado para PostgreSQL.")
    parser.add_argument(
        "--sqlite-path",
        type=Path,
        default=DATABASE_PATH,
        help="Caminho do SQLite legado.",
    )
    parser.add_argument(
        "--database-url",
        default=os.getenv("PRESENCA_DATABASE_URL", "").strip(),
        help="URL PostgreSQL de destino. Também pode vir de PRESENCA_DATABASE_URL.",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    if not args.database_url:
        raise RuntimeError("Informe --database-url ou PRESENCA_DATABASE_URL.")
    os.environ["PRESENCA_DATABASE_URL"] = args.database_url
    secret_key = os.getenv("APP_SECRET_KEY", "").strip() or DEV_FALLBACK_SECRET_KEY
    counts = migrate_sqlite_to_postgres(
        sqlite_path=args.sqlite_path,
        secret_key=secret_key,
    )
    for table_name, count in counts.items():
        print(f"{table_name}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
