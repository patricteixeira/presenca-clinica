from __future__ import annotations

import shutil
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from app.database import get_connection, init_database
from app.services.audit_integrity import AuditIntegrityService
from scripts import migrate_sqlite_to_postgres as migration_script
from scripts.migrate_sqlite_to_postgres import migrate_sqlite_to_postgres
from tests.postgres_helpers import drop_test_schema, require_postgres_url


class PostgreSQLMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        require_postgres_url()
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        self.base_path = temp_root / f"migration_{self._testMethodName}"
        if self.base_path.exists():
            shutil.rmtree(self.base_path, ignore_errors=True)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.sqlite_path = self.base_path / "legacy.db"
        self.database_path = self.base_path / "target.db"

    def tearDown(self) -> None:
        drop_test_schema(self.database_path)
        shutil.rmtree(self.base_path, ignore_errors=True)

    def test_migration_preserves_ids_counts_and_audit_chain(self) -> None:
        secret_key = "migration-secret"
        self._create_legacy_sqlite(secret_key=secret_key)

        counts = migrate_sqlite_to_postgres(
            sqlite_path=self.sqlite_path,
            database_path=self.database_path,
            secret_key=secret_key,
        )

        self.assertEqual(counts["patients"], 1)
        self.assertEqual(counts["users"], 1)
        self.assertEqual(counts["audit_logs"], 1)
        with get_connection(database_path=self.database_path) as connection:
            patient = connection.execute("SELECT * FROM patients WHERE id = %s", (4,)).fetchone()
            user = connection.execute("SELECT * FROM users WHERE id = %s", (10,)).fetchone()
            audit = connection.execute("SELECT * FROM audit_logs WHERE id = %s", (12,)).fetchone()
            cursor = connection.execute(
                """
                INSERT INTO patients (full_name, document_id, created_at, updated_at)
                VALUES (%s, %s, %s, %s)
                """,
                ("Paciente novo", "DOC-NEW", "2026-05-14T00:00:00Z", "2026-05-14T00:00:00Z"),
            )

        self.assertEqual(patient["full_name"], "Maria SQLite")
        self.assertEqual(patient["city"], "Cidade Exemplo")
        self.assertEqual(user["username"], "admin.sqlite")
        self.assertEqual(audit["action"], "migration.test")
        self.assertGreater(int(cursor.lastrowid), 4)

    def test_cli_no_longer_accepts_secret_key_argument(self) -> None:
        """A chave de auditoria deve vir do ambiente, não de argumento visível no processo."""
        with patch("sys.argv", ["migrate_sqlite_to_postgres.py", "--secret-key", "segredo"]):
            with self.assertRaises(SystemExit):
                migration_script._parse_args()

    def _create_legacy_sqlite(self, *, secret_key: str) -> None:
        integrity = AuditIntegrityService(secret_key=secret_key)
        created_at = "2026-05-14T10:00:00Z"
        event_hash = integrity.event_hash(
            actor_user_id=10,
            action="migration.test",
            entity_type="patient",
            entity_id=4,
            status="success",
            route="/patients",
            source_hash="source-hash",
            metadata_json="{}",
            created_at=created_at,
            prev_hash="",
        )
        with sqlite3.connect(self.sqlite_path) as connection:
            connection.executescript(
                """
                CREATE TABLE patients (
                    id INTEGER PRIMARY KEY,
                    full_name TEXT NOT NULL,
                    document_id TEXT NOT NULL,
                    document_id_lookup TEXT NOT NULL,
                    medical_record TEXT NOT NULL,
                    medical_record_lookup TEXT NOT NULL,
                    city TEXT NOT NULL,
                    birth_date TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    is_active INTEGER NOT NULL,
                    anonymized_at TEXT NOT NULL
                );
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL,
                    is_active INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE audit_runtime_state (
                    id INTEGER PRIMARY KEY,
                    secret_fingerprint TEXT NOT NULL
                );
                CREATE TABLE audit_chain_state (
                    id INTEGER PRIMARY KEY,
                    revision INTEGER NOT NULL
                );
                CREATE TABLE audit_logs (
                    id INTEGER PRIMARY KEY,
                    actor_user_id INTEGER,
                    action TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id INTEGER,
                    status TEXT NOT NULL,
                    route TEXT NOT NULL,
                    source_hash TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL
                );
                """
            )
            connection.execute(
                """
                INSERT INTO patients (
                    id, full_name, document_id, document_id_lookup,
                    medical_record, medical_record_lookup, city, birth_date,
                    phone, notes, created_at, updated_at, is_active, anonymized_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    4,
                    "Maria SQLite",
                    "DOC-4",
                    "doc-lookup",
                    "PRONT-4",
                    "record-lookup",
                    "Cidade Exemplo",
                    "1980-01-01",
                    "31999999999",
                    "Observação",
                    created_at,
                    created_at,
                    1,
                    "",
                ),
            )
            connection.execute(
                """
                INSERT INTO users (
                    id, username, password_hash, role, is_active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (10, "admin.sqlite", "hash", "admin", 1, created_at, created_at),
            )
            connection.execute(
                "INSERT INTO audit_runtime_state (id, secret_fingerprint) VALUES (?, ?)",
                (1, integrity.secret_fingerprint()),
            )
            connection.execute(
                "INSERT INTO audit_chain_state (id, revision) VALUES (?, ?)",
                (1, 1),
            )
            connection.execute(
                """
                INSERT INTO audit_logs (
                    id, actor_user_id, action, entity_type, entity_id, status,
                    route, source_hash, metadata_json, created_at, prev_hash, event_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    12,
                    10,
                    "migration.test",
                    "patient",
                    4,
                    "success",
                    "/patients",
                    "source-hash",
                    "{}",
                    created_at,
                    "",
                    event_hash,
                ),
            )
            connection.commit()


class SchemaIndexTests(unittest.TestCase):
    """Valida índices críticos de performance criados por init_database."""

    def setUp(self) -> None:
        """Prepara um schema isolado para o teste."""
        require_postgres_url()
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        self.base_path = temp_root / f"schema_idx_{self._testMethodName}"
        self.database_path = self.base_path / "test.db"
        drop_test_schema(self.database_path)

    def tearDown(self) -> None:
        """Dropa o schema criado pelo teste."""
        drop_test_schema(self.database_path)

    def test_attendance_records_patient_id_is_indexed(self) -> None:
        """Histórico do paciente e folha de frequência filtram por patient_id.

        Sem este índice, cada consulta de histórico faz seq scan em
        attendance_records — degrada com o volume de atendimentos (FK sem índice
        não é indexada automaticamente no PostgreSQL).
        """
        init_database(database_path=self.database_path)
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT indexname
                FROM pg_indexes
                WHERE schemaname = current_schema()
                  AND tablename = 'attendance_records'
                """
            ).fetchall()
        index_names = {row["indexname"] for row in rows}
        self.assertIn("idx_attendance_patient_id", index_names)


if __name__ == "__main__":
    unittest.main()
