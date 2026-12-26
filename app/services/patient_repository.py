"""Camada de persistência de pacientes com as preocupacoes de criptografia isoladas dos casos de uso."""

from __future__ import annotations

import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from app.config import DATABASE_PATH
from app.database import DatabaseIntegrityError, get_connection, init_database
from app.models import AttendanceCandidate, Patient, PatientSummary, RadiotherapyProcedure
from app.services.auth_common import UNASSIGNED_UNIT_SENTINEL, _as_timestamp
from app.services.data_protection import DataProtector
from app.services.patient_lookup_index import PatientLookupIndex
from app.services.patient_storage_migrator import PatientStorageMigrator


# Identificadores SQL constantes, independentes dos valores do formulário.
_SCOPE = "id, created_at, updated_at, unit_id, is_active, anonymized_at"
_SHEET = (_SCOPE + ", full_name, medical_record, birth_date, attendance, appointment_datetime, city, doctor, "
          "bed, same_registration, cns, sex, marital_status, district, state, apac_number, apac_validity")
_PATIENT_COLUMNS = {
    "scope": _SCOPE,
    "receipt": _SCOPE + ", full_name, document_id, medical_record",
    "history": _SCOPE + ", full_name, document_id, medical_record, phone, birth_date, photo_data",
    "sheet": _SHEET,
    "edit": _SHEET + ", document_id, phone, notes, photo_data",
    "full": _SHEET + ", document_id, phone, notes, photo_data, biometric_template",
}


@dataclass(frozen=True, repr=False)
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
    def patient_operation_lock(self, patient_id: int, *, viewer_unit_id: int | None = None) -> Iterator[None]:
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
            # A cópia coordenada detém o bloqueio exclusivo até terminar o dump e o acervo.
            connection.execute("SELECT pg_advisory_xact_lock_shared(842130, 1)")
            connection.execute("SELECT pg_advisory_xact_lock(%s)", (patient_id,))
            row = connection.execute(
                "SELECT is_active, unit_id FROM patients WHERE id = %s",
                (patient_id,),
            ).fetchone()
            if row is None:
                raise ValueError("Paciente não encontrado.")
            if viewer_unit_id is not None and (row["unit_id"] or UNASSIGNED_UNIT_SENTINEL) != viewer_unit_id:
                raise PermissionError("A unidade do cadastro foi alterada.")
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
        """Página completa para os consumidores internos que precisam do cadastro."""
        ids, total = self._page_patient_ids(search, limit, offset, viewer_unit_id)
        return self._load_patients_by_ids(ids, viewer_unit_id), total

    def _page_patient_ids(
        self, search: str, limit: int | None, offset: int, viewer_unit_id: int | None,
    ) -> tuple[list[int], int]:
        term = search.strip().casefold()
        if not term:
            return self._list_active_patient_ids_by_name(limit=limit, offset=offset, viewer_unit_id=viewer_unit_id)
        ids = self._patient_ids_for_search(term, viewer_unit_id=viewer_unit_id)
        start = max(0, offset)
        end = None if limit is None else start + max(1, limit)
        return ids[start:end], len(ids)

    def page_patient_summaries(
        self, *, search: str, limit: int, offset: int, viewer_unit_id: int | None,
    ) -> tuple[list[PatientSummary], int]:
        """Evita transferir e decifrar dados que a listagem não exibe."""
        ids, total = self._page_patient_ids(search, limit, offset, viewer_unit_id)
        if not ids:
            return [], total
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT id, full_name, document_id, medical_record, birth_date, phone, updated_at,
                       COALESCE(photo_data, '') <> '' AS has_photo,
                       COALESCE(biometric_template, '') <> '' AS has_biometrics
                FROM patients WHERE is_active AND id = ANY(%s)
                  AND (%s::integer IS NULL OR unit_id IS NOT DISTINCT FROM NULLIF(%s, -1))
                """,
                (ids, viewer_unit_id, viewer_unit_id),
            ).fetchall()
        procedures = self._procedures_by_patient([row["id"] for row in rows])
        summaries = {row["id"]: self._patient_summary(row, procedures.get(row["id"], ())) for row in rows}
        return [summaries[key] for key in ids if key in summaries], total

    def _patient_summary(self, row, procedures: tuple[RadiotherapyProcedure, ...]) -> PatientSummary:
        return PatientSummary(
            id=row["id"],
            full_name=self._decrypt_field("full_name", row["full_name"]) or "",
            document_id=self._decrypt_field("document_id", row["document_id"]) or "",
            medical_record=self._decrypt_field("medical_record", row["medical_record"]) or "",
            birth_date=self._decrypt_field("birth_date", row["birth_date"]) or "",
            phone=self._decrypt_field("phone", row["phone"]) or "",
            updated_at=row["updated_at"],
            procedures=procedures,
            has_photo=row["has_photo"],
            has_biometrics=row["has_biometrics"],
        )

    def count_patients(self, *, search: str = "", viewer_unit_id: int | None = None) -> int:
        """Conta os pacientes cadastrados conforme o filtro informado."""
        term = search.strip()
        if not term:
            if viewer_unit_id is not None:
                with get_connection(database_path=self.database_path) as connection:
                    row = connection.execute(
                        "SELECT COUNT(*) AS total FROM patients WHERE is_active = TRUE AND (unit_id IS NOT DISTINCT FROM NULLIF(%s, -1))",
                        (viewer_unit_id,),
                    ).fetchone()
            else:
                with get_connection(database_path=self.database_path) as connection:
                    row = connection.execute(
                        "SELECT COUNT(*) AS total FROM patients WHERE is_active = TRUE"
                    ).fetchone()
            return int(row["total"]) if row else 0
        _, total = self._page_patient_ids(term, 1, 0, viewer_unit_id)
        return total

    def count_patients_with_biometrics(self, *, viewer_unit_id: int | None = None) -> int:
        """Conta os pacientes que já possuem biometria cadastrada."""
        unit_clause = ""
        parameters: tuple[object, ...] = ()
        if viewer_unit_id is not None:
            unit_clause = " AND (unit_id IS NOT DISTINCT FROM NULLIF(%s, -1))"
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

    def get_attendance_candidate(
        self, patient_id: int, *, viewer_unit_id: int | None = None,
    ) -> AttendanceCandidate | None:
        """Filtra por unidade e biometria antes de abrir os identificadores do paciente escolhido."""
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                """
                SELECT id, full_name, document_id, medical_record FROM patients
                WHERE id = %s AND is_active AND biometric_template IS NOT NULL AND biometric_template <> ''
                  AND (%s::integer IS NULL OR unit_id IS NOT DISTINCT FROM NULLIF(%s, -1))
                """,
                (patient_id, viewer_unit_id, viewer_unit_id),
            ).fetchone()
        return self._attendance_candidate(row) if row else None

    def _attendance_candidate(self, row) -> AttendanceCandidate:
        return AttendanceCandidate(
            id=row["id"],
            full_name=self._decrypt_field("full_name", row["full_name"]) or "",
            document_id=self._decrypt_field("document_id", row["document_id"]) or "",
            medical_record=self._decrypt_field("medical_record", row["medical_record"]) or "",
        )

    def get_patient(self, patient_id: int, *, purpose: str = "full", viewer_unit_id: int | None = None) -> Patient | None:
        """A projeção vem da aplicação. O escopo é conferido antes de abrir qualquer campo."""
        columns = _PATIENT_COLUMNS[purpose]
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                f"SELECT {columns} FROM patients WHERE id = %s", (patient_id,)
            ).fetchone()
        if not row:
            return None
        if viewer_unit_id is not None and (row["unit_id"] or UNASSIGNED_UNIT_SENTINEL) != viewer_unit_id:
            raise PermissionError("Cadastro fora da unidade autorizada.")
        procedures = self._procedures_by_patient([patient_id]) if purpose in ("full", "edit", "sheet") else {}
        return self._row_to_patient(row, procedures.get(patient_id, ()))

    def verification_template(self, patient_id: int) -> str:
        """Somente sob o bloqueio do paciente, depois de validar unidade e estado."""
        with get_connection(self.database_path) as db:
            row = db.execute("SELECT biometric_template FROM patients WHERE id = %s AND is_active",
                             (patient_id,)).fetchone()
        if not row or not row["biometric_template"]:
            raise ValueError("O paciente selecionado ainda não possui biometria cadastrada.")
        return self._decrypt_field("biometric_template", row["biometric_template"]) or ""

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

    def _procedures_by_patient(self, ids: list[int]) -> dict[int, tuple[RadiotherapyProcedure, ...]]:
        """Carrega os procedimentos da página em lote, na ordem do cadastro."""
        if not ids:
            return {}
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT link.patient_id, proc.code, proc.name
                FROM patient_radiotherapy_procedures AS link
                JOIN radiotherapy_procedures AS proc ON proc.code = link.procedure_code
                WHERE link.patient_id = ANY(%s)
                ORDER BY link.patient_id, link.position, proc.display_order, proc.code
                """,
                (ids,),
            ).fetchall()
        grouped: dict[int, list[RadiotherapyProcedure]] = {}
        for row in rows:
            grouped.setdefault(row["patient_id"], []).append(self._row_to_procedure(row))
        return {key: tuple(values) for key, values in grouped.items()}

    @staticmethod
    def _row_to_procedure(row) -> RadiotherapyProcedure:
        """Converte uma linha do catálogo em procedimento."""
        return RadiotherapyProcedure(
            code=row["code"],
            name=row["name"],
        )

    def _row_to_patient(self, row, procedures: tuple[RadiotherapyProcedure, ...]) -> Patient:
        """Converte uma linha do banco em paciente."""
        def opened(field: str) -> str:
            return (self._decrypt_field(field, row[field]) or "") if field in row else ""

        return Patient(
            id=row["id"],
            full_name=opened("full_name"),
            document_id=opened("document_id"),
            medical_record=opened("medical_record"),
            attendance=opened("attendance"),
            city=opened("city"),
            district=opened("district"),
            state=opened("state"),
            doctor=opened("doctor"),
            bed=opened("bed"),
            appointment_datetime=opened("appointment_datetime"),
            same_registration=opened("same_registration"),
            cns=opened("cns"),
            sex=opened("sex"),
            marital_status=opened("marital_status"),
            apac_number=opened("apac_number"),
            apac_validity=opened("apac_validity"),
            birth_date=opened("birth_date"),
            phone=opened("phone"),
            notes=opened("notes"),
            biometric_template=self._decrypt_field("biometric_template", row["biometric_template"])
            if "biometric_template" in row else None,
            photo_data=opened("photo_data"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            is_active=bool(row["is_active"]) if "is_active" in row.keys() else True,
            anonymized_at=((row["anonymized_at"] or "") or None)
            if "anonymized_at" in row.keys()
            else None,
            procedures=procedures,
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
                      AND (unit_id IS NOT DISTINCT FROM NULLIF(%s, -1))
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
                      AND (unit_id IS NOT DISTINCT FROM NULLIF(%s, -1))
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

    def _load_patients_by_ids(self, patient_ids: list[int], viewer_unit_id: int | None) -> list[Patient]:
        """Confere o escopo novamente ao ler a página selecionada."""
        if not patient_ids:
            return []
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT * FROM patients WHERE is_active AND id = ANY(%s)
                  AND (%s::integer IS NULL OR unit_id IS NOT DISTINCT FROM NULLIF(%s, -1))
                """,
                (patient_ids, viewer_unit_id, viewer_unit_id),
            ).fetchall()
        procedures = self._procedures_by_patient([row["id"] for row in rows])
        patients = {row["id"]: self._row_to_patient(row, procedures.get(row["id"], ())) for row in rows}
        return [patients[key] for key in patient_ids if key in patients]

    def _list_active_patient_ids_by_name(
        self,
        *,
        limit: int | None,
        offset: int,
        viewer_unit_id: int | None = None,
    ) -> tuple[list[int], int]:
        """Lista identificadores ativos em ordem alfabética pelo nome descriptografado.

        A-08: viewer_unit_id!=None restringe ao conjunto da unidade indicada.
        """
        if viewer_unit_id is not None:
            with get_connection(database_path=self.database_path) as connection:
                rows = connection.execute(
                    """
                    SELECT id, full_name
                    FROM patients
                    WHERE is_active = TRUE
                      AND (unit_id IS NOT DISTINCT FROM NULLIF(%s, -1))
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
