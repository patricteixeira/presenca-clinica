"""Camada de persistência de pacientes com as preocupacoes de criptografia isoladas dos casos de uso."""

from __future__ import annotations

import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from app.config import DATABASE_PATH
from app.database import DatabaseIntegrityError, get_connection, init_database
from app.models import Patient, RadiotherapyProcedure
from app.services.auth_common import _as_timestamp
from app.services.data_protection import DataProtector
from app.services.patient_lookup_index import PatientLookupIndex
from app.services.patient_storage_migrator import PatientStorageMigrator


@dataclass(frozen=True)
class PatientWriteData:
    """Campos normalizados do paciente prontos para persistência criptografada."""

    full_name: str
    document_id: str
    medical_record: str
    attendance: str
    city: str
    district: str
    state: str
    doctor: str
    bed: str
    appointment_datetime: str
    same_registration: str
    cns: str
    sex: str
    marital_status: str
    apac_number: str
    apac_validity: str
    birth_date: str
    phone: str
    notes: str
    biometric_template: str
    photo_data: str
    procedure_codes: tuple[str, ...] = ()
    unit_id: int | None = None  # A-08: None = sem unidade atribuída


class PatientRepository:
    """Cuida da persistência criptografada e da leitura operacional dos registros de pacientes."""

    def __init__(
        self,
        database_path: Path = DATABASE_PATH,
        *,
        data_protector: DataProtector | None = None,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.database_path = database_path
        self.data_protector = data_protector or DataProtector()
        self.lookup_index = PatientLookupIndex(secret_key=self.data_protector.secret_key)
        self.storage_migrator = PatientStorageMigrator(
            database_path=self.database_path,
            data_protector=self.data_protector,
            lookup_index=self.lookup_index,
        )

    def initialize_storage(self) -> None:
        """Inicializa o esquema e delega as migrações do armazenamento de pacientes."""

        init_database(database_path=self.database_path)
        self.migrate_temporal_storage()
        self.migrate_encrypted_storage()
        self.migrate_search_storage()
        self.migrate_name_trigrams()

    @contextmanager
    def patient_operation_lock(self, patient_id: int) -> Iterator[None]:
        """Serializa operações concorrentes sobre o mesmo paciente (A-01).

        Usa apenas `pg_advisory_xact_lock(patient_id)` — um lock cooperativo por id que
        NÃO é um row-level lock. Razão: o caller dispara operações em **outras** conexões
        (INSERTs em attendance_records via FK, UPDATEs em patients via repositório), e
        qualquer `FOR UPDATE`/`FOR NO KEY UPDATE` que esta conexão segurasse na linha
        bloquearia a próxima conexão da mesma chain — testamos e reproduz deadlock.

        O advisory lock garante exclusão mútua entre quem entra por aqui (toda escrita ou
        remoção de paciente passa por `patient_operation_lock`), e o cheque `is_active`
        feito dentro do lock fecha o TOCTOU sem precisar do row lock. Como toda mutação
        de paciente passa por esta porta, ninguém anonimiza ou atualiza sem esperar a fila.
        Outros pacientes seguem em paralelo (lock é por id).
        """
        with get_connection(database_path=self.database_path) as connection:
            connection.execute("SELECT pg_advisory_xact_lock(%s)", (patient_id,))
            row = connection.execute(
                "SELECT is_active FROM patients WHERE id = %s",
                (patient_id,),
            ).fetchone()
            if row is None:
                raise ValueError("Paciente não encontrado.")
            if not row["is_active"]:
                raise ValueError("O paciente já foi removido do fluxo operacional.")
            yield

    def list_patients(self, *, search: str = "", viewer_unit_id: int | None = None) -> list[Patient]:
        """Carrega pacientes e preserva a ordenação da interface."""

        items, _ = self.page_patients(search=search, limit=None, offset=0, viewer_unit_id=viewer_unit_id)
        return items

    def list_radiotherapy_procedures(self) -> list[RadiotherapyProcedure]:
        """Lista o catálogo de procedimentos de radioterapia."""
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT code, name
                FROM radiotherapy_procedures
                ORDER BY display_order ASC, code ASC
                """
            ).fetchall()
        return [self._row_to_procedure(row) for row in rows]

    def page_patients(
        self,
        *,
        search: str = "",
        limit: int | None,
        offset: int = 0,
        viewer_unit_id: int | None = None,
    ) -> tuple[list[Patient], int]:
        """Retorna uma página de pacientes.

        A-08: viewer_unit_id!=None restringe a listagem a pacientes desta unidade
        ou sem unidade atribuída (legado/irrestrito).
        """
        term = search.strip().casefold()
        if not term:
            patient_ids, total = self._list_active_patient_ids_by_name(
                limit=limit,
                offset=offset,
                viewer_unit_id=viewer_unit_id,
            )
            return self._load_patients_by_ids(patient_ids), total

        patient_ids = self._patient_ids_for_search(term, viewer_unit_id=viewer_unit_id)
        total = len(patient_ids)
        safe_offset = max(0, offset)
        if limit is None:
            page_ids = patient_ids[safe_offset:]
        else:
            safe_limit = max(1, limit)
            page_ids = patient_ids[safe_offset : safe_offset + safe_limit]
        return self._load_patients_by_ids(page_ids), total

    def count_patients(self, *, search: str = "", viewer_unit_id: int | None = None) -> int:
        """Conta os pacientes cadastrados conforme o filtro informado."""
        term = search.strip()
        if not term:
            if viewer_unit_id is not None:
                with get_connection(database_path=self.database_path) as connection:
                    row = connection.execute(
                        "SELECT COUNT(*) AS total FROM patients WHERE is_active = TRUE AND (unit_id = %s OR unit_id IS NULL)",
                        (viewer_unit_id,),
                    ).fetchone()
            else:
                with get_connection(database_path=self.database_path) as connection:
                    row = connection.execute(
                        "SELECT COUNT(*) AS total FROM patients WHERE is_active = TRUE"
                    ).fetchone()
            return int(row["total"]) if row else 0
        _, total = self.page_patients(search=term, limit=1, offset=0, viewer_unit_id=viewer_unit_id)
        return total

    def count_patients_with_biometrics(self, *, viewer_unit_id: int | None = None) -> int:
        """Conta os pacientes que já possuem biometria cadastrada."""
        unit_clause = ""
        parameters: tuple[object, ...] = ()
        if viewer_unit_id is not None:
            unit_clause = " AND (unit_id = %s OR unit_id IS NULL)"
            parameters = (viewer_unit_id,)
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                f"""
                SELECT COUNT(*) AS total
                FROM patients
                WHERE is_active = TRUE
                  AND biometric_template IS NOT NULL
                  AND biometric_template != ''
                  {unit_clause}
                """,
                parameters,
            ).fetchone()
        return int(row["total"]) if row else 0

    def list_patients_with_biometrics(self, *, viewer_unit_id: int | None = None) -> list[Patient]:
        """Lista apenas os pacientes que já possuem biometria cadastrada."""
        return self._load_patients_by_ids(
            self._list_active_patient_ids_with_biometrics(viewer_unit_id=viewer_unit_id)
        )

    def get_patient(self, patient_id: int) -> Patient | None:
        """Obtém o paciente."""
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM patients WHERE id = %s",
                (patient_id,),
            ).fetchone()
        return self._row_to_patient(row) if row else None

    def create_patient(self, patient_data: PatientWriteData) -> Patient:
        """Persiste um novo paciente depois de garantir CPF/documento e prontuário/laudo únicos."""

        self.assert_document_is_unique(patient_data.document_id)
        self.assert_medical_record_is_unique(patient_data.medical_record)
        now = _as_timestamp()
        try:
            with get_connection(database_path=self.database_path) as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO patients (
                        full_name,
                        document_id,
                        document_id_lookup,
                        medical_record,
                        medical_record_lookup,
                        attendance,
                        city,
                        district,
                        state,
                        doctor,
                        bed,
                        appointment_datetime,
                        same_registration,
                        cns,
                        sex,
                        marital_status,
                        apac_number,
                        apac_validity,
                        birth_date,
                        phone,
                        notes,
                        biometric_template,
                        photo_data,
                        full_name_trigrams,
                        unit_id,
                        created_at,
                        updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        self._encrypt_field("full_name", patient_data.full_name),
                        self._encrypt_field("document_id", patient_data.document_id),
                        self.lookup_index.document_lookup_value(patient_data.document_id),
                        self._encrypt_field("medical_record", patient_data.medical_record),
                        self.lookup_index.medical_record_lookup_value(patient_data.medical_record),
                        self._encrypt_field("attendance", patient_data.attendance),
                        self._encrypt_field("city", patient_data.city),
                        self._encrypt_field("district", patient_data.district),
                        self._encrypt_field("state", patient_data.state),
                        self._encrypt_field("doctor", patient_data.doctor),
                        self._encrypt_field("bed", patient_data.bed),
                        self._encrypt_field("appointment_datetime", patient_data.appointment_datetime),
                        self._encrypt_field("same_registration", patient_data.same_registration),
                        self._encrypt_field("cns", patient_data.cns),
                        self._encrypt_field("sex", patient_data.sex),
                        self._encrypt_field("marital_status", patient_data.marital_status),
                        self._encrypt_field("apac_number", patient_data.apac_number),
                        self._encrypt_field("apac_validity", patient_data.apac_validity),
                        self._encrypt_field("birth_date", patient_data.birth_date),
                        self._encrypt_field("phone", patient_data.phone),
                        self._encrypt_field("notes", patient_data.notes),
                        self._encrypt_field("biometric_template", patient_data.biometric_template),
                        self._encrypt_field("photo_data", patient_data.photo_data),
                        self.lookup_index.name_trigram_tokens(patient_data.full_name),
                        patient_data.unit_id,
                        now,
                        now,
                    ),
                )
                inserted = cursor.fetchone()
                patient_id = int(inserted["id"])
                self._replace_patient_procedures(
                    connection,
                    patient_id=int(patient_id),
                    procedure_codes=patient_data.procedure_codes,
                    linked_at=now,
                )
        except DatabaseIntegrityError as error:
            raise ValueError(
                "Já existe um paciente cadastrado com esse documento ou prontuário."
            ) from error

        patient = self.get_patient(patient_id)
        if patient is None:
            raise RuntimeError("Não foi possível recuperar o paciente cadastrado.")
        return patient

    def update_patient(self, patient_id: int, patient_data: PatientWriteData) -> Patient:
        """Persiste alterações preservando CPF/documento e prontuário/laudo únicos.

        A-01: o lock cooperativo por paciente deve ser obtido pelo *caller* via
        `patient_operation_lock`. Re-adquirir aqui causaria deadlock quando chamado de
        dentro do contexto (ex.: `remove_patient_from_system`). Mantemos `AND is_active=TRUE`
        no `WHERE` como cinto de segurança no nível da linha.
        """
        self.assert_document_is_unique(patient_data.document_id, ignore_patient_id=patient_id)
        self.assert_medical_record_is_unique(
            patient_data.medical_record,
            ignore_patient_id=patient_id,
        )
        now = _as_timestamp()
        try:
            with get_connection(database_path=self.database_path) as connection:
                connection.execute(
                    """
                    UPDATE patients
                    SET
                        full_name = %s,
                        document_id = %s,
                        document_id_lookup = %s,
                        medical_record = %s,
                        medical_record_lookup = %s,
                        attendance = %s,
                        city = %s,
                        district = %s,
                        state = %s,
                        doctor = %s,
                        bed = %s,
                        appointment_datetime = %s,
                        same_registration = %s,
                        cns = %s,
                        sex = %s,
                        marital_status = %s,
                        apac_number = %s,
                        apac_validity = %s,
                        birth_date = %s,
                        phone = %s,
                        notes = %s,
                        biometric_template = %s,
                        photo_data = %s,
                        full_name_trigrams = %s,
                        unit_id = %s,
                        updated_at = %s
                    WHERE id = %s AND is_active = TRUE
                    """,
                    (
                        self._encrypt_field("full_name", patient_data.full_name),
                        self._encrypt_field("document_id", patient_data.document_id),
                        self.lookup_index.document_lookup_value(patient_data.document_id),
                        self._encrypt_field("medical_record", patient_data.medical_record),
                        self.lookup_index.medical_record_lookup_value(patient_data.medical_record),
                        self._encrypt_field("attendance", patient_data.attendance),
                        self._encrypt_field("city", patient_data.city),
                        self._encrypt_field("district", patient_data.district),
                        self._encrypt_field("state", patient_data.state),
                        self._encrypt_field("doctor", patient_data.doctor),
                        self._encrypt_field("bed", patient_data.bed),
                        self._encrypt_field("appointment_datetime", patient_data.appointment_datetime),
                        self._encrypt_field("same_registration", patient_data.same_registration),
                        self._encrypt_field("cns", patient_data.cns),
                        self._encrypt_field("sex", patient_data.sex),
                        self._encrypt_field("marital_status", patient_data.marital_status),
                        self._encrypt_field("apac_number", patient_data.apac_number),
                        self._encrypt_field("apac_validity", patient_data.apac_validity),
                        self._encrypt_field("birth_date", patient_data.birth_date),
                        self._encrypt_field("phone", patient_data.phone),
                        self._encrypt_field("notes", patient_data.notes),
                        self._encrypt_field("biometric_template", patient_data.biometric_template),
                        self._encrypt_field("photo_data", patient_data.photo_data),
                        self.lookup_index.name_trigram_tokens(patient_data.full_name),
                        patient_data.unit_id,
                        now,
                        patient_id,
                    ),
                )
                self._replace_patient_procedures(
                    connection,
                    patient_id=patient_id,
                    procedure_codes=patient_data.procedure_codes,
                    linked_at=now,
                )
        except DatabaseIntegrityError as error:
            raise ValueError(
                "Já existe um paciente cadastrado com esse documento ou prontuário."
            ) from error

        updated = self.get_patient(patient_id)
        if updated is None:
            raise RuntimeError("Não foi possível atualizar o paciente.")
        return updated

    def anonymize_patient(self, patient_id: int) -> Patient:
        """Anonimiza o cadastro de um paciente sem remover a linha referenciada pelo histórico.

        A-01: o caller (`PatientService.remove_patient_from_system`) já abriu o
        `patient_operation_lock` por id e revalidou is_active. Aqui só fazemos o trabalho
        de dados — re-adquirir o advisory lock deadlockaria com o caller.
        """
        anonymized_name = f"Paciente removido #{patient_id:08d}"
        anonymized_document = f"REMOVIDO-{patient_id:08d}"
        anonymized_record = f"PRONT-REMOVIDO-{patient_id:08d}"
        anonymized_at = _as_timestamp()
        with get_connection(database_path=self.database_path) as connection:
            connection.execute(
                "DELETE FROM patient_radiotherapy_procedures WHERE patient_id = %s",
                (patient_id,),
            )
            connection.execute(
                """
                UPDATE patients
                SET
                    full_name = %s,
                    document_id = %s,
                    document_id_lookup = %s,
                    medical_record = %s,
                    medical_record_lookup = %s,
                    attendance = %s,
                    city = %s,
                    district = %s,
                    state = %s,
                    doctor = %s,
                    bed = %s,
                    appointment_datetime = %s,
                    same_registration = %s,
                    cns = %s,
                    sex = %s,
                    marital_status = %s,
                    apac_number = %s,
                    apac_validity = %s,
                    birth_date = %s,
                    phone = %s,
                    notes = %s,
                    biometric_template = %s,
                    photo_data = %s,
                    full_name_trigrams = '{}'::TEXT[],
                    is_active = FALSE,
                    anonymized_at = %s,
                    updated_at = %s
                WHERE id = %s AND is_active = TRUE
                """,
                (
                    self._encrypt_field("full_name", anonymized_name),
                    self._encrypt_field("document_id", anonymized_document),
                    self.lookup_index.document_lookup_value(anonymized_document),
                    self._encrypt_field("medical_record", anonymized_record),
                    self.lookup_index.medical_record_lookup_value(anonymized_record),
                    self._encrypt_field("attendance", ""),
                    self._encrypt_field("city", ""),
                    self._encrypt_field("district", ""),
                    self._encrypt_field("state", ""),
                    self._encrypt_field("doctor", ""),
                    self._encrypt_field("bed", ""),
                    self._encrypt_field("appointment_datetime", ""),
                    self._encrypt_field("same_registration", ""),
                    self._encrypt_field("cns", ""),
                    self._encrypt_field("sex", ""),
                    self._encrypt_field("marital_status", ""),
                    self._encrypt_field("apac_number", ""),
                    self._encrypt_field("apac_validity", ""),
                    self._encrypt_field("birth_date", ""),
                    self._encrypt_field("phone", ""),
                    self._encrypt_field("notes", ""),
                    self._encrypt_field("biometric_template", ""),
                    self._encrypt_field("photo_data", ""),
                    anonymized_at,
                    anonymized_at,
                    patient_id,
                ),
            )

        updated = self.get_patient(patient_id)
        if updated is None:
            raise RuntimeError("Não foi possível anonimizar o paciente.")
        return updated

    def assert_document_is_unique(
        self,
        document_id: str,
        *,
        ignore_patient_id: int | None = None,
    ) -> None:
        """Impede documento duplicado antes da persistência usando índice cego estável."""

        candidate_lookup = self.lookup_index.document_lookup_value(document_id)
        if not candidate_lookup:
            return

        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                """
                SELECT id
                FROM patients
                WHERE document_id_lookup = %s
                """,
                (candidate_lookup,),
            ).fetchone()
        if row and (ignore_patient_id is None or int(row["id"]) != ignore_patient_id):
            raise ValueError(
                "Já existe um paciente cadastrado com esse documento."
            )

    def assert_medical_record_is_unique(
        self,
        medical_record: str,
        *,
        ignore_patient_id: int | None = None,
    ) -> None:
        """Impede prontuário duplicado antes da persistência usando índice cego estável."""

        candidate_lookup = self.lookup_index.medical_record_lookup_value(medical_record)
        if not candidate_lookup:
            return

        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                """
                SELECT id
                FROM patients
                WHERE medical_record_lookup = %s
                """,
                (candidate_lookup,),
            ).fetchone()
        if row and (ignore_patient_id is None or int(row["id"]) != ignore_patient_id):
            raise ValueError(
                "Já existe um paciente cadastrado com esse prontuário."
            )

    def migrate_temporal_storage(self) -> None:
        """Delega a migração temporal legada para o componente dedicado."""
        self.storage_migrator.migrate_temporal_storage()

    def migrate_encrypted_storage(self) -> None:
        """Delega a migração criptográfica legada para o componente dedicado."""
        self.storage_migrator.migrate_encrypted_storage()

    def migrate_search_storage(self) -> None:
        """Delega a reconstrução dos índices cegos para o componente de migração."""
        self.storage_migrator.migrate_search_storage()

    def migrate_name_trigrams(self) -> None:
        """Delega a migração do índice de trigramas de nome para o componente dedicado."""
        self.storage_migrator.migrate_name_trigrams()

    def _encrypt_field(self, field_name: str, value: str | None) -> str | None:
        """Criptografa um campo."""
        return self.data_protector.encrypt_text(
            value,
            purpose=f"patient.{field_name}",
        )

    def _decrypt_field(self, field_name: str, value: str | None) -> str | None:
        """Descriptografa um campo."""
        return self.data_protector.decrypt_text(
            value,
            purpose=f"patient.{field_name}",
        )

    def _replace_patient_procedures(
        self,
        connection,
        *,
        patient_id: int,
        procedure_codes: tuple[str, ...],
        linked_at: str,
    ) -> None:
        """Substitui os vínculos de radioterapia do paciente."""
        connection.execute(
            "DELETE FROM patient_radiotherapy_procedures WHERE patient_id = %s",
            (patient_id,),
        )
        connection.executemany(
            """
            INSERT INTO patient_radiotherapy_procedures (
                patient_id,
                procedure_code,
                position,
                linked_at
            ) VALUES (%s, %s, %s, %s)
            """,
            (
                (patient_id, procedure_code, index, linked_at)
                for index, procedure_code in enumerate(procedure_codes)
            ),
        )

    def _patient_procedures(self, patient_id: int | None) -> tuple[RadiotherapyProcedure, ...]:
        """Carrega os procedimentos vinculados ao paciente."""
        if patient_id is None:
            return ()
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT
                    radiotherapy_procedures.code,
                    radiotherapy_procedures.name
                FROM patient_radiotherapy_procedures
                INNER JOIN radiotherapy_procedures
                    ON radiotherapy_procedures.code = patient_radiotherapy_procedures.procedure_code
                WHERE patient_radiotherapy_procedures.patient_id = %s
                ORDER BY patient_radiotherapy_procedures.position ASC,
                         radiotherapy_procedures.display_order ASC,
                         radiotherapy_procedures.code ASC
                """,
                (patient_id,),
            ).fetchall()
        return tuple(self._row_to_procedure(row) for row in rows)

    @staticmethod
    def _row_to_procedure(row) -> RadiotherapyProcedure:
        """Converte uma linha do catálogo em procedimento."""
        return RadiotherapyProcedure(
            code=row["code"],
            name=row["name"],
        )

    def _row_to_patient(self, row) -> Patient:
        """Converte uma linha do banco em paciente."""
        return Patient(
            id=row["id"],
            full_name=self._decrypt_field("full_name", row["full_name"]) or "",
            document_id=self._decrypt_field("document_id", row["document_id"]) or "",
            medical_record=self._decrypt_field("medical_record", row["medical_record"]) or "",
            attendance=self._decrypt_field("attendance", row["attendance"]) or "",
            city=self._decrypt_field("city", row["city"]) or "",
            district=self._decrypt_field("district", row["district"]) or "",
            state=self._decrypt_field("state", row["state"]) or "",
            doctor=self._decrypt_field("doctor", row["doctor"]) or "",
            bed=self._decrypt_field("bed", row["bed"]) or "",
            appointment_datetime=self._decrypt_field("appointment_datetime", row["appointment_datetime"]) or "",
            same_registration=self._decrypt_field("same_registration", row["same_registration"]) or "",
            cns=self._decrypt_field("cns", row["cns"]) or "",
            sex=self._decrypt_field("sex", row["sex"]) or "",
            marital_status=self._decrypt_field("marital_status", row["marital_status"]) or "",
            apac_number=self._decrypt_field("apac_number", row["apac_number"]) or "",
            apac_validity=self._decrypt_field("apac_validity", row["apac_validity"]) or "",
            birth_date=self._decrypt_field("birth_date", row["birth_date"]) or "",
            phone=self._decrypt_field("phone", row["phone"]) or "",
            notes=self._decrypt_field("notes", row["notes"]) or "",
            biometric_template=self._decrypt_field(
                "biometric_template",
                row["biometric_template"],
            ),
            photo_data=self._decrypt_field("photo_data", row["photo_data"]) or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            is_active=bool(row["is_active"]) if "is_active" in row.keys() else True,
            anonymized_at=((row["anonymized_at"] or "") or None)
            if "anonymized_at" in row.keys()
            else None,
            procedures=self._patient_procedures(row["id"]),
            unit_id=int(row["unit_id"]) if "unit_id" in row.keys() and row["unit_id"] is not None else None,
        )

    def _identifier_patient_ids_for_search(self, term: str, *, viewer_unit_id: int | None = None) -> list[int]:
        """Localiza paciente por CPF/documento ou prontuário/laudo usando índice cego."""

        document_lookup = self.lookup_index.document_lookup_value(term)
        medical_record_lookup = self.lookup_index.medical_record_lookup_value(term)
        if not document_lookup and not medical_record_lookup:
            return []
        if viewer_unit_id is not None:
            with get_connection(database_path=self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT id
                    FROM patients
                    WHERE is_active = TRUE
                      AND (unit_id = %s OR unit_id IS NULL)
                      AND (
                        document_id_lookup = %s
                        OR medical_record_lookup = %s
                      )
                    ORDER BY id DESC
                    """,
                    (viewer_unit_id, document_lookup, medical_record_lookup),
                ).fetchall()
        else:
            with get_connection(database_path=self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT id
                    FROM patients
                    WHERE is_active = TRUE
                      AND (
                        document_id_lookup = %s
                        OR medical_record_lookup = %s
                      )
                    ORDER BY id DESC
                    """,
                    (document_lookup, medical_record_lookup),
                ).fetchall()
        return [int(row["id"]) for row in rows]

    def _patient_ids_for_search(self, term: str, *, viewer_unit_id: int | None = None) -> list[int]:
        """Localiza por CPF/documento, prontuário/laudo ou nome."""
        patient_ids = self._identifier_patient_ids_for_search(term, viewer_unit_id=viewer_unit_id)
        if patient_ids:
            return patient_ids
        return self._name_patient_ids_for_search(term, viewer_unit_id=viewer_unit_id)

    def _name_patient_ids_for_search(self, term: str, *, viewer_unit_id: int | None = None) -> list[int]:
        """M-03: shortlist via índice GIN de trigramas; descriptografa só os candidatos.

        O índice full_name_trigrams (GIN) reduz a busca de O(n) descriptografias DPAPI
        para O(candidatos), onde candidatos << total de pacientes para termos de 3+ chars.
        A verificação final decripta apenas os shortlistados para confirmar o match exato.
        Termos normalizados com menos de 3 caracteres retornam lista vazia — buscas amplas
        demais forçariam varredura equivalente à varredura linear que queremos evitar.
        """
        if not term:
            return []
        search_tokens = self.lookup_index.name_search_tokens(term)
        if not search_tokens:
            # Termo normalizado com menos de 3 chars: recusa busca que degeneraria em O(n).
            return []
        if viewer_unit_id is not None:
            with get_connection(database_path=self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT id, full_name
                    FROM patients
                    WHERE is_active = TRUE
                      AND (unit_id = %s OR unit_id IS NULL)
                      AND full_name_trigrams @> %s::TEXT[]
                    ORDER BY id DESC
                    """,
                    (viewer_unit_id, search_tokens),
                ).fetchall()
        else:
            with get_connection(database_path=self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT id, full_name
                    FROM patients
                    WHERE is_active = TRUE
                      AND full_name_trigrams @> %s::TEXT[]
                    ORDER BY id DESC
                    """,
                    (search_tokens,),
                ).fetchall()
        # Verificação final: descriptografa apenas os shortlistados pelo índice GIN.
        # Usa a mesma normalização dos trigramas para aceitar busca sem diacríticos.
        normalized_term = self.lookup_index._normalize_name(term)
        matches: list[tuple[str, int]] = []
        for row in rows:
            full_name = self._decrypt_field("full_name", row["full_name"]) or ""
            if normalized_term in self.lookup_index._normalize_name(full_name):
                matches.append((full_name, int(row["id"])))
        matches.sort(key=lambda item: (self._patient_name_sort_key(item[0]), item[1]))
        return [patient_id for _, patient_id in matches]

    def _load_patients_by_ids(self, patient_ids: list[int]) -> list[Patient]:
        """Carrega pacientes por identificadores."""
        if not patient_ids:
            return []
        placeholders = ",".join("%s" for _ in patient_ids)
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                f"SELECT * FROM patients WHERE id IN ({placeholders})",
                tuple(patient_ids),
            ).fetchall()
        patients_by_id = {
            int(row["id"]): self._row_to_patient(row)
            for row in rows
        }
        return [patients_by_id[patient_id] for patient_id in patient_ids if patient_id in patients_by_id]

    def _list_active_patient_ids_by_name(
        self,
        *,
        limit: int | None,
        offset: int,
        viewer_unit_id: int | None = None,
    ) -> tuple[list[int], int]:
        """Lista identificadores ativos em ordem alfabética pelo nome descriptografado.

        A-08: viewer_unit_id!=None restringe ao conjunto desta unidade + sem unidade.
        """
        if viewer_unit_id is not None:
            with get_connection(database_path=self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT id, full_name
                    FROM patients
                    WHERE is_active = TRUE
                      AND (unit_id = %s OR unit_id IS NULL)
                    """,
                    (viewer_unit_id,),
                ).fetchall()
        else:
            with get_connection(database_path=self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT id, full_name
                    FROM patients
                    WHERE is_active = TRUE
                    """
                ).fetchall()
        ordered = sorted(
            (
                (
                    self._patient_name_sort_key(
                        self._decrypt_field("full_name", row["full_name"]) or ""
                    ),
                    int(row["id"]),
                )
                for row in rows
            ),
            key=lambda item: (item[0], item[1]),
        )
        safe_offset = max(0, offset)
        if limit is None:
            page = ordered[safe_offset:]
        else:
            page = ordered[safe_offset : safe_offset + max(1, limit)]
        return [patient_id for _, patient_id in page], len(ordered)

    @staticmethod
    def _patient_name_sort_key(full_name: str) -> str:
        normalized = " ".join(full_name.casefold().split())
        decomposed = unicodedata.normalize("NFKD", normalized)
        return "".join(
            character
            for character in decomposed
            if not unicodedata.combining(character)
        )

    def _list_active_patient_ids_with_biometrics(
        self,
        *,
        viewer_unit_id: int | None = None,
    ) -> list[int]:
        """Lista pacientes com biometria ativa sem varredura com descriptografia prévia."""

        unit_clause = ""
        parameters: tuple[object, ...] = ()
        if viewer_unit_id is not None:
            unit_clause = " AND (unit_id = %s OR unit_id IS NULL)"
            parameters = (viewer_unit_id,)
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                f"""
                SELECT id
                FROM patients
                WHERE is_active = TRUE
                  AND biometric_template IS NOT NULL
                  AND biometric_template != ''
                  {unit_clause}
                ORDER BY id DESC
                """,
                parameters,
            ).fetchall()
        return [int(row["id"]) for row in rows]
