"""Migrações e normalizações do armazenamento criptografado de pacientes."""

from __future__ import annotations

import json
from pathlib import Path

from app.config import DATABASE_PATH
from app.database import get_connection, vacuum_database
from app.services.auth_common import _as_timestamp, _parse_timestamp
from app.services.data_protection import DataProtector
from app.services.patient_lookup_index import PatientLookupIndex


class PatientStorageMigrator:
    """Concentra as migrações do armazenamento de pacientes fora do CRUD operacional."""

    _ENCRYPTED_FIELDS = (
        "full_name",
        "document_id",
        "medical_record",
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
    )

    def __init__(
        self,
        database_path: Path = DATABASE_PATH,
        *,
        data_protector: DataProtector,
        lookup_index: PatientLookupIndex,
    ) -> None:
        """Inicializa a instância com as dependências usadas nas migrações."""
        self.database_path = database_path
        self.data_protector = data_protector
        self.lookup_index = lookup_index

    def migrate_temporal_storage(self) -> None:
        """Normaliza timestamps legados persistidos no cadastro de pacientes."""
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT id, created_at, updated_at, biometric_template
                FROM patients
                """
            ).fetchall()
            for row in rows:
                created_at = self._normalize_timestamp_value(row["created_at"])
                updated_at = self._normalize_timestamp_value(row["updated_at"])
                biometric_template = self._normalize_biometric_template_timestamp(
                    row["biometric_template"]
                )
                if (
                    created_at != row["created_at"]
                    or updated_at != row["updated_at"]
                    or biometric_template != row["biometric_template"]
                ):
                    connection.execute(
                        """
                        UPDATE patients
                        SET created_at = %s, updated_at = %s, biometric_template = %s
                        WHERE id = %s
                        """,
                        (
                            created_at,
                            updated_at,
                            biometric_template,
                            row["id"],
                        ),
                    )

    def migrate_encrypted_storage(self) -> None:
        """Regrava payloads legados no formato criptográfico atual quando necessário."""
        if not self.data_protector.enabled:
            return
        changed = False
        with get_connection(database_path=self.database_path) as connection:
            field_sql = ", ".join(self._ENCRYPTED_FIELDS)
            rows = connection.execute(
                f"SELECT id, {field_sql} FROM patients"
            ).fetchall()
            for row in rows:
                encrypted_values = {
                    field: self.data_protector.normalize_encrypted_text(
                        row[field],
                        purpose=f"patient.{field}",
                    )
                    for field in self._ENCRYPTED_FIELDS
                }
                if any(encrypted_values[field] != row[field] for field in self._ENCRYPTED_FIELDS):
                    set_sql = ", ".join(f"{field} = %s" for field in self._ENCRYPTED_FIELDS)
                    connection.execute(
                        f"UPDATE patients SET {set_sql} WHERE id = %s",
                        tuple(encrypted_values[field] for field in self._ENCRYPTED_FIELDS)
                        + (row["id"],),
                    )
                    changed = True
        if changed:
            vacuum_database(database_path=self.database_path)

    def migrate_search_storage(self) -> None:
        """Reconstrói índices cegos de CPF/documento e prontuário/laudo."""
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT id, full_name, document_id, document_id_lookup,
                       medical_record, medical_record_lookup
                FROM patients
                """
            ).fetchall()
            for row in rows:
                patient_id = int(row["id"])
                document_id = self._decrypt_field("document_id", row["document_id"]) or ""
                medical_record = self._decrypt_field("medical_record", row["medical_record"]) or ""
                document_lookup = self.lookup_index.document_lookup_value(document_id)
                medical_record_lookup = self.lookup_index.medical_record_lookup_value(medical_record)
                if (row["document_id_lookup"] or "") != document_lookup:
                    connection.execute(
                        """
                        UPDATE patients
                        SET document_id_lookup = %s
                        WHERE id = %s
                        """,
                        (document_lookup, patient_id),
                    )
                if (row["medical_record_lookup"] or "") != medical_record_lookup:
                    connection.execute(
                        """
                        UPDATE patients
                        SET medical_record_lookup = %s
                        WHERE id = %s
                        """,
                        (medical_record_lookup, patient_id),
                    )

    def migrate_name_trigrams(self) -> None:
        """M-03: popula full_name_trigrams para pacientes ativos com índice de nome vazio.

        Idempotente: skipa pacientes que já possuem tokens (full_name_trigrams != '{}').
        Pacientes anonimizados (is_active=FALSE) mantêm array vazio — o campo foi zerado
        em anonymize_patient e eles não aparecem em buscas (filtro is_active=TRUE no SELECT).
        """
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT id, full_name
                FROM patients
                WHERE full_name_trigrams = '{}'::TEXT[]
                  AND is_active = TRUE
                """
            ).fetchall()
            for row in rows:
                full_name = self._decrypt_field("full_name", row["full_name"]) or ""
                tokens = self.lookup_index.name_trigram_tokens(full_name)
                if tokens:
                    connection.execute(
                        "UPDATE patients SET full_name_trigrams = %s WHERE id = %s",
                        (tokens, int(row["id"])),
                    )

    def _encrypt_field(self, field_name: str, value: str | None) -> str | None:
        """Criptografa um campo sensível do paciente para regravação em migração."""
        return self.data_protector.encrypt_text(
            value,
            purpose=f"patient.{field_name}",
        )

    def _decrypt_field(self, field_name: str, value: str | None) -> str | None:
        """Descriptografa um campo sensível do paciente durante a migração."""
        return self.data_protector.decrypt_text(
            value,
            purpose=f"patient.{field_name}",
        )

    @staticmethod
    def _normalize_timestamp_value(value: str | None) -> str | None:
        """Normaliza um timestamp legado sem alterar valores vazios ou inválidos."""
        clean = (value or "").strip()
        if not clean:
            return value
        try:
            return _as_timestamp(_parse_timestamp(clean))
        except ValueError:
            return value

    def _normalize_biometric_template_timestamp(self, value: str | None) -> str | None:
        """Normaliza o `enrolled_at` dentro do payload biométrico quando ele existir."""
        clean_value = value or ""
        if not clean_value:
            return value
        payload_text = self._decrypt_field("biometric_template", clean_value) or ""
        if not payload_text:
            return value
        try:
            payload = json.loads(payload_text)
        except json.JSONDecodeError:
            return value
        enrolled_at = payload.get("enrolled_at", "")
        normalized_enrolled_at = self._normalize_timestamp_value(enrolled_at)
        if normalized_enrolled_at == enrolled_at:
            return value
        payload["enrolled_at"] = normalized_enrolled_at
        normalized_payload = json.dumps(payload)
        return self._encrypt_field("biometric_template", normalized_payload)
