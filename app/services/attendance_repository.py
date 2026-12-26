"""Camada de persistência dos registros de presença e dos metadados criptografados."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.config import DATABASE_PATH, DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from app.database import get_connection, init_database, vacuum_database
from app.models import AttendanceRecord
from app.services.auth_common import _as_timestamp, _parse_timestamp
from app.services.data_protection import DataProtector


@dataclass(frozen=True, repr=False)
class AttendanceRecordWriteData:
    """Campos normalizados de presença prontos para persistência."""

    patient_id: int
    check_in_at: str
    biometric_score: float
    biometric_mode: str
    status: str
    notes: str


class AttendanceRepository:
    """Armazena registros de presença e descriptografa os dados retornados para a camada da aplicação."""

    def __init__(
        self,
        database_path: Path = DATABASE_PATH,
        *,
        data_protector: DataProtector | None = None,
        receipt_archive=None,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.database_path = database_path
        self.data_protector = data_protector or DataProtector()
        self.receipt_archive = receipt_archive

    def initialize_storage(self) -> None:
        """Inicializa o esquema e executa as migrações dos registros de presença."""

        init_database(database_path=self.database_path)
        self.migrate_temporal_storage()
        self.migrate_encrypted_storage()

    def list_records(
        self,
        *,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
        viewer_unit_id: int | None = None,
    ) -> list[AttendanceRecord]:
        """Lista os registros."""
        safe_limit = max(1, min(limit, MAX_PAGE_SIZE))
        safe_offset = max(0, offset)
        unit_clause = ""
        parameters: list[object] = []
        if viewer_unit_id is not None:
            unit_clause = "WHERE (patients.unit_id IS NOT DISTINCT FROM NULLIF(%s, -1))"
            parameters.append(viewer_unit_id)
        parameters.extend([safe_limit, safe_offset])
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                f"""
                SELECT
                    attendance_records.id,
                    attendance_records.patient_id,
                    patients.full_name AS patient_name,
                    attendance_records.check_in_at,
                    attendance_records.biometric_score,
                    attendance_records.biometric_mode,
                    attendance_records.status,
                    attendance_records.exported_file,
                    attendance_records.notes
                FROM attendance_records
                INNER JOIN patients ON patients.id = attendance_records.patient_id
                {unit_clause}
                ORDER BY attendance_records.check_in_at DESC, attendance_records.id DESC
                LIMIT %s OFFSET %s
                """,
                tuple(parameters),
            ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def count_records(self, *, viewer_unit_id: int | None = None) -> int:
        """Conta os registros de presença armazenados."""
        if viewer_unit_id is not None:
            with get_connection(database_path=self.database_path) as connection:
                row = connection.execute(
                    """
                    SELECT COUNT(*) AS total
                    FROM attendance_records
                    INNER JOIN patients ON patients.id = attendance_records.patient_id
                    WHERE patients.unit_id IS NOT DISTINCT FROM NULLIF(%s, -1)
                    """,
                    (viewer_unit_id,),
                ).fetchone()
            return int(row["total"]) if row else 0
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM attendance_records"
            ).fetchone()
        return int(row["total"]) if row else 0

    def list_patient_records(
        self,
        *,
        patient_id: int,
        start_at: str = "",
        end_at: str = "",
        limit: int | None = None,
        offset: int = 0,
    ) -> list[AttendanceRecord]:
        """Lista os registros do paciente."""
        clauses = ["attendance_records.patient_id = %s"]
        parameters: list[object] = [patient_id]
        if start_at:
            clauses.append("attendance_records.check_in_at >= %s")
            parameters.append(start_at)
        if end_at:
            clauses.append("attendance_records.check_in_at < %s")
            parameters.append(end_at)

        sql = f"""
            SELECT
                attendance_records.id,
                attendance_records.patient_id,
                patients.full_name AS patient_name,
                attendance_records.check_in_at,
                attendance_records.biometric_score,
                attendance_records.biometric_mode,
                attendance_records.status,
                attendance_records.exported_file,
                attendance_records.notes
            FROM attendance_records
            INNER JOIN patients ON patients.id = attendance_records.patient_id
            WHERE {' AND '.join(clauses)}
            ORDER BY attendance_records.check_in_at DESC, attendance_records.id DESC
        """
        safe_offset = max(0, offset)
        if limit is not None:
            safe_limit = max(1, min(limit, MAX_PAGE_SIZE))
            sql += " LIMIT %s OFFSET %s"
            parameters.extend([safe_limit, safe_offset])
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(sql, tuple(parameters)).fetchall()
        return [self._row_to_record(row) for row in rows]

    def count_patient_records(
        self,
        *,
        patient_id: int,
        start_at: str = "",
        end_at: str = "",
    ) -> int:
        """Conta os registros de presença de um paciente dentro do filtro selecionado."""
        clauses = ["patient_id = %s"]
        parameters: list[object] = [patient_id]
        if start_at:
            clauses.append("check_in_at >= %s")
            parameters.append(start_at)
        if end_at:
            clauses.append("check_in_at < %s")
            parameters.append(end_at)
        sql = f"SELECT COUNT(*) AS total FROM attendance_records WHERE {' AND '.join(clauses)}"
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(sql, tuple(parameters)).fetchone()
        return int(row["total"]) if row else 0

    def create_record(self, record_data: AttendanceRecordWriteData) -> int:
        """Cria registro."""
        with get_connection(database_path=self.database_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO attendance_records (
                    patient_id,
                    check_in_at,
                    biometric_score,
                    biometric_mode,
                    status,
                    exported_file,
                    notes
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    record_data.patient_id,
                    record_data.check_in_at,
                    record_data.biometric_score,
                    record_data.biometric_mode,
                    record_data.status,
                    "",
                    self._encrypt_record_field("notes", record_data.notes),
                ),
            )
            row = cursor.fetchone()
            return int(row["id"])

    def set_exported_file(self, record_id: int, exported_file: str) -> None:
        """Define exported arquivo."""
        with get_connection(database_path=self.database_path) as connection:
            connection.execute(
                """
                UPDATE attendance_records
                SET exported_file = %s
                WHERE id = %s
                """,
                (
                    self._encrypt_record_field("exported_file", exported_file),
                    record_id,
                ),
            )

    def delete_record(self, record_id: int) -> None:
        """Remove um registro de presença quando a gravação do comprovante falha."""

        with get_connection(database_path=self.database_path) as connection:
            connection.execute(
                "DELETE FROM attendance_records WHERE id = %s",
                (record_id,),
            )

    def anonymize_patient_history(self, patient_id: int) -> None:
        """Remove PII operacional do histórico de presença de um paciente mantido por retenção."""

        with get_connection(database_path=self.database_path) as connection:
            connection.execute(
                """
                UPDATE attendance_records
                SET notes = %s, exported_file = %s
                WHERE patient_id = %s
                """,
                (
                    self._encrypt_record_field("notes", ""),
                    self._encrypt_record_field("exported_file", ""),
                    patient_id,
                ),
            )

    def get_record(
        self,
        record_id: int,
        *,
        viewer_unit_id: int | None = None,
    ) -> AttendanceRecord | None:
        """Obtém um registro."""
        unit_clause = ""
        parameters: list[object] = [record_id]
        if viewer_unit_id is not None:
            unit_clause = "AND (patients.unit_id IS NOT DISTINCT FROM NULLIF(%s, -1))"
            parameters.append(viewer_unit_id)
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                f"""
                SELECT
                    attendance_records.id,
                    attendance_records.patient_id,
                    patients.full_name AS patient_name,
                    attendance_records.check_in_at,
                    attendance_records.biometric_score,
                    attendance_records.biometric_mode,
                    attendance_records.status,
                    attendance_records.exported_file,
                    attendance_records.notes
                FROM attendance_records
                INNER JOIN patients ON patients.id = attendance_records.patient_id
                WHERE attendance_records.id = %s
                  {unit_clause}
                """,
                tuple(parameters),
            ).fetchone()
        return self._row_to_record(row) if row else None

    def migrate_temporal_storage(self) -> None:
        """Migra o armazenamento temporário legado."""
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT id, check_in_at
                FROM attendance_records
                """
            ).fetchall()
            for row in rows:
                normalized = self._normalize_timestamp_value(row["check_in_at"])
                if normalized != row["check_in_at"]:
                    connection.execute(
                        """
                        UPDATE attendance_records
                        SET check_in_at = %s
                        WHERE id = %s
                        """,
                        (normalized, row["id"]),
                    )

    def migrate_encrypted_storage(self) -> None:
        """Migra o armazenamento criptografado legado."""
        if not self.data_protector.enabled:
            return
        changed = False
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT id, notes, exported_file
                FROM attendance_records
                """
            ).fetchall()
            for row in rows:
                migrated_path = row["exported_file"]
                if self.receipt_archive is not None:
                    migrated_path = self.receipt_archive.normalize_stored_receipt_path(row["exported_file"])
                encrypted_notes = self.data_protector.normalize_encrypted_text(
                    row["notes"],
                    purpose="attendance_record.notes",
                )
                encrypted_exported_file = self.data_protector.normalize_encrypted_text(
                    migrated_path,
                    purpose="attendance_record.exported_file",
                )
                if (
                    encrypted_notes != row["notes"]
                    or encrypted_exported_file != row["exported_file"]
                ):
                    connection.execute(
                        """
                        UPDATE attendance_records
                        SET notes = %s, exported_file = %s
                        WHERE id = %s
                        """,
                        (
                            encrypted_notes,
                            encrypted_exported_file,
                            row["id"],
                        ),
                    )
                    changed = True
        if changed:
            vacuum_database(database_path=self.database_path)

    def _encrypt_record_field(self, field_name: str, value: str | None) -> str | None:
        """Criptografa um campo de registro."""
        return self.data_protector.encrypt_text(
            value,
            purpose=f"attendance_record.{field_name}",
        )

    def _decrypt_record_field(self, field_name: str, value: str | None) -> str | None:
        """Descriptografa um campo de registro."""
        return self.data_protector.decrypt_text(
            value,
            purpose=f"attendance_record.{field_name}",
        )

    def _decrypt_patient_field(self, field_name: str, value: str | None) -> str | None:
        """Descriptografa um campo de paciente."""
        return self.data_protector.decrypt_text(
            value,
            purpose=f"patient.{field_name}",
        )

    @staticmethod
    def _normalize_timestamp_value(value: str | None) -> str | None:
        """Normaliza um valor de timestamp."""
        clean = (value or "").strip()
        if not clean:
            return value
        try:
            return _as_timestamp(_parse_timestamp(clean))
        except ValueError:
            return value

    def _row_to_record(self, row) -> AttendanceRecord:
        """Converte uma linha do banco em registro."""
        return AttendanceRecord(
            id=row["id"],
            patient_id=row["patient_id"],
            patient_name=self._decrypt_patient_field("full_name", row["patient_name"]) or "",
            check_in_at=row["check_in_at"],
            biometric_score=row["biometric_score"],
            biometric_mode=row["biometric_mode"],
            status=row["status"],
            exported_file=self._decrypt_record_field(
                "exported_file",
                row["exported_file"],
            )
            or "",
            notes=self._decrypt_record_field("notes", row["notes"]) or "",
        )
