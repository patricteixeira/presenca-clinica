"""Casos de uso de cadastro de pacientes para o sistema web interno."""

from __future__ import annotations

from collections.abc import Callable
import base64
import binascii
from pathlib import Path

import simplejpeg

from app.config import (
    APP_ALLOW_MOCK_BIOMETRICS,
    APP_ENV,
    DATABASE_PATH,
    DEFAULT_PAGE_SIZE,
    EXPORTS_DIR,
    MAX_BIOMETRIC_SAMPLE_LENGTH,
    MAX_BIRTH_DATE_LENGTH,
    MAX_DOCUMENT_LENGTH,
    MAX_MEDICAL_RECORD_LENGTH,
    MAX_NAME_LENGTH,
    MAX_NOTES_LENGTH,
    MAX_PAGE_SIZE,
    MAX_PATIENT_PRINT_FIELD_LENGTH,
    MAX_PATIENT_PHOTO_BYTES,
    MAX_PHONE_LENGTH,
)
from app.database import business_transaction
from app.formatting import normalize_birth_date_input
from app.models import AttendanceCandidate, Patient, PatientSummary, RadiotherapyProcedure
from app.services.attendance_receipts import AttendanceReceiptArchive
from app.services.attendance_repository import AttendanceRepository
from app.services.biometric import (
    BiometricProvider,
    BiometricTemplate,
    ensure_biometric_provider_allowed,
    resolve_biometric_provider,
)
from app.services.data_protection import DataProtector
from app.services.patient_repository import PatientRepository, PatientWriteData


class PatientService:
    """Coordena validação do paciente, cadastro biométrico e persistência no repositório."""

    def __init__(
        self,
        database_path: Path = DATABASE_PATH,
        exports_dir: Path = EXPORTS_DIR,
        biometric_provider: BiometricProvider | None = None,
        data_protector: DataProtector | None = None,
        *,
        initialize_runtime: bool = False,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.database_path = database_path
        self.exports_dir = exports_dir
        # Sem injeção explícita, o provider vem da configuração
        # (APP_BIOMETRIC_PROVIDER) — mock apenas quando nada foi configurado.
        self.biometric_provider = biometric_provider or resolve_biometric_provider()
        ensure_biometric_provider_allowed(
            self.biometric_provider,
            app_env=APP_ENV,
            allow_mock=APP_ALLOW_MOCK_BIOMETRICS,
        )
        self.data_protector = data_protector or DataProtector()
        self.repository = PatientRepository(
            database_path=self.database_path,
            data_protector=self.data_protector,
        )
        self.receipt_archive = AttendanceReceiptArchive(
            exports_dir=self.exports_dir,
            data_protector=self.data_protector,
        )
        self.attendance_repository = AttendanceRepository(
            database_path=self.database_path,
            data_protector=self.data_protector,
            receipt_archive=self.receipt_archive,
        )
        if initialize_runtime:
            self.initialize_runtime()

    def initialize_runtime(self) -> None:
        """Inicializa o esquema e as migrações exigidos pelo fluxo de pacientes."""

        self.repository.initialize_storage()

    def list_patients(
        self,
        search: str = "",
        *,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
        viewer_unit_id: int | None = None,
    ) -> list[Patient]:
        """Retorna um recorte filtrado de pacientes usando a mesma ordenação mostrada na interface."""

        return self.page_patients(search=search, limit=limit, offset=offset, viewer_unit_id=viewer_unit_id)[0]

    def page_patients(
        self,
        search: str = "",
        *,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
        viewer_unit_id: int | None = None,
    ) -> tuple[list[Patient], int]:
        """Retorna uma página de pacientes.

        A-08: viewer_unit_id!=None restringe a resultados apenas da unidade informada.
        """
        safe_limit = max(1, min(limit, MAX_PAGE_SIZE))
        safe_offset = max(0, offset)
        return self.repository.page_patients(
            search=search,
            limit=safe_limit,
            offset=safe_offset,
            viewer_unit_id=viewer_unit_id,
        )

    def page_patient_summaries(
        self,
        search: str = "",
        *,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
        viewer_unit_id: int | None = None,
    ) -> tuple[list[PatientSummary], int]:
        """Página mínima para a interface e a API."""
        return self.repository.page_patient_summaries(
            search=search,
            limit=max(1, min(limit, MAX_PAGE_SIZE)),
            offset=max(0, offset),
            viewer_unit_id=viewer_unit_id,
        )

    def count_patients(self, search: str = "", *, viewer_unit_id: int | None = None) -> int:
        """Conta os pacientes cadastrados conforme o filtro informado."""
        return self.repository.count_patients(search=search, viewer_unit_id=viewer_unit_id)

    def count_patients_with_biometrics(self, *, viewer_unit_id: int | None = None) -> int:
        """Conta os pacientes que já possuem biometria cadastrada."""
        return self.repository.count_patients_with_biometrics(viewer_unit_id=viewer_unit_id)

    def _enroll_biometrics(self, sample: str) -> str:
        """Nunca repassa mensagens internas do leitor ao formulário."""
        message = "Não foi possível cadastrar a biometria. Confira a amostra e o leitor."
        try:
            model = self.biometric_provider.enroll(sample)
        except Exception:
            raise ValueError(message) from None
        if not isinstance(model, BiometricTemplate) or model.provider != self.biometric_provider.provider_name:
            raise ValueError(message)
        if not isinstance(model.digest, str) or not model.digest.strip():
            raise ValueError(message)
        return model.to_json()

    def get_attendance_candidate(
        self, patient_id: int, *, viewer_unit_id: int | None = None,
    ) -> AttendanceCandidate | None:
        """Obtém apenas o paciente apto que a recepção escolheu."""
        return self.repository.get_attendance_candidate(patient_id, viewer_unit_id=viewer_unit_id)

    def get_patient(self, patient_id: int, *, purpose: str = "full", viewer_unit_id: int | None = None) -> Patient | None:
        """Obtém o paciente."""
        return self.repository.get_patient(patient_id, purpose=purpose, viewer_unit_id=viewer_unit_id)

    def list_radiotherapy_procedures(self) -> list[RadiotherapyProcedure]:
        """Lista os procedimentos de radioterapia disponíveis para vínculo."""
        return self.repository.list_radiotherapy_procedures()

    def create_patient(
        self,
        *,
        full_name: str,
        document_id: str,
        medical_record: str | None = None,
        birth_date: str,
        phone: str,
        notes: str,
        biometric_sample: str,
        photo_data: str = "",
        procedure_codes: str | list[str] | tuple[str, ...] | None = None,
        attendance: str = "",
        city: str = "",
        district: str = "",
        state: str = "",
        doctor: str = "",
        bed: str = "",
        appointment_datetime: str = "",
        same_registration: str = "",
        cns: str = "",
        sex: str = "",
        marital_status: str = "",
        apac_number: str = "",
        apac_validity: str = "",
        unit_id: int | None = None,
    ) -> Patient:
        """Cria um registro de paciente após normalizar a entrada e cadastrar a amostra biométrica."""

        patient_input = self._build_patient_write_data(
            full_name=full_name,
            document_id=document_id,
            medical_record=medical_record or "",
            birth_date=birth_date,
            phone=phone,
            notes=notes,
            biometric_sample=biometric_sample,
            current_biometric_template="",
            photo_data=photo_data,
            current_photo_data="",
            biometric_required=True,
            procedure_codes=procedure_codes,
            attendance=attendance,
            city=city,
            district=district,
            state=state,
            doctor=doctor,
            bed=bed,
            appointment_datetime=appointment_datetime,
            same_registration=same_registration,
            cns=cns,
            sex=sex,
            marital_status=marital_status,
            apac_number=apac_number,
            apac_validity=apac_validity,
            unit_id=unit_id,
        )
        return self.repository.create_patient(patient_input)

    def update_patient(
        self,
        patient_id: int,
        *,
        full_name: str,
        document_id: str,
        medical_record: str | None = None,
        birth_date: str,
        phone: str,
        notes: str,
        biometric_sample: str = "",
        photo_data: str = "",
        procedure_codes: str | list[str] | tuple[str, ...] | None = None,
        attendance: str | None = None,
        city: str | None = None,
        district: str | None = None,
        state: str | None = None,
        doctor: str | None = None,
        bed: str | None = None,
        appointment_datetime: str | None = None,
        same_registration: str | None = None,
        cns: str | None = None,
        sex: str | None = None,
        marital_status: str | None = None,
        apac_number: str | None = None,
        apac_validity: str | None = None,
        unit_id: int | None = None,
        preserve_unit: bool = False,
        viewer_unit_id: int | None = None,
    ) -> Patient:
        """Atualiza um registro de paciente e só recadastra a biometria quando há nova amostra.

        A-08: `unit_id` sobrescreve a unidade; `preserve_unit=True` mantém a unidade atual.
        Por padrão (unit_id=None, preserve_unit=False), a unidade é definida como NULL.
        """

        # A-01: lê o estado atual (para preencher campos opcionais a partir do que existe no
        # banco) e segura o lock cooperativo enquanto monta o write_data + faz o UPDATE,
        # evitando que uma remoção concorrente reintroduza PII via update fora do staging.
        with self.repository.patient_operation_lock(patient_id, viewer_unit_id=viewer_unit_id):
            current = self.get_patient(patient_id)
            if current is None:
                raise ValueError("Paciente não encontrado.")
            effective_unit_id = current.unit_id if preserve_unit else unit_id
            patient_input = self._build_patient_write_data(
                full_name=full_name,
                document_id=document_id,
                medical_record=current.medical_record if medical_record is None else medical_record,
                birth_date=birth_date,
                phone=phone,
                notes=notes,
                biometric_sample=biometric_sample,
                current_biometric_template=current.biometric_template or "",
                photo_data=photo_data,
                current_photo_data=current.photo_data,
                biometric_required=False,
                procedure_codes=(
                    tuple(procedure.code for procedure in current.procedures)
                    if procedure_codes is None
                    else procedure_codes
                ),
                attendance=current.attendance if attendance is None else attendance,
                city=current.city if city is None else city,
                district=current.district if district is None else district,
                state=current.state if state is None else state,
                doctor=current.doctor if doctor is None else doctor,
                bed=current.bed if bed is None else bed,
                appointment_datetime=(
                    current.appointment_datetime
                    if appointment_datetime is None
                    else appointment_datetime
                ),
                same_registration=(
                    current.same_registration
                    if same_registration is None
                    else same_registration
                ),
                cns=current.cns if cns is None else cns,
                sex=current.sex if sex is None else sex,
                marital_status=current.marital_status if marital_status is None else marital_status,
                apac_number=current.apac_number if apac_number is None else apac_number,
                apac_validity=current.apac_validity if apac_validity is None else apac_validity,
                unit_id=effective_unit_id,
            )
            return self.repository.update_patient(patient_id, patient_input)

    def _ensure_approved_revision(self, patient_id: int, revision: str | None) -> None:
        if revision is None:
            return
        current = self.repository.get_patient(patient_id, purpose="scope")
        if current is None or current.updated_at != revision:
            raise PermissionError

    def remove_patient_from_system(
        self, patient_id: int, *, viewer_unit_id: int | None = None, approved_revision: str | None = None,
        on_removed: Callable[[int], None] | None = None,
    ) -> Patient:
        """Remove o paciente do fluxo operacional por anonimização, mantendo auditoria e integridade histórica."""

        # A-01: segura o lock do paciente para que listing + staging + anonimização
        # aconteçam em fila única. Sem o lock, uma presença concorrente cria registro
        # entre o list e a anonimização, gerando recibo fora do staging.
        staged: list[tuple[Path, Path]] = []
        lock = self.repository.patient_operation_lock(patient_id, viewer_unit_id=viewer_unit_id)
        with business_transaction(self.database_path), lock:
            self._ensure_approved_revision(patient_id, approved_revision)
            records = self.attendance_repository.list_patient_records(patient_id=patient_id, limit=None)
            removed = self._anonymize(patient_id, records, staged, on_removed)
        self._delete_staged_receipts(staged)
        return removed

    def _anonymize(self, patient_id, records, staged, on_removed) -> Patient:
        try:
            self._stage_receipts_for_removal(records, staged)
            return self._remove_history(patient_id, on_removed)
        except BaseException:
            self._restore_staged_receipts(staged)
            raise

    def _remove_history(self, patient_id: int, on_removed) -> Patient:
        removed = self.repository.anonymize_patient(patient_id)
        self.attendance_repository.anonymize_patient_history(patient_id)
        if on_removed:
            on_removed(patient_id)
        return removed

    def _build_patient_write_data(
        self,
        *,
        full_name: str,
        document_id: str,
        medical_record: str,
        birth_date: str,
        phone: str,
        notes: str,
        biometric_sample: str,
        current_biometric_template: str,
        photo_data: str,
        current_photo_data: str,
        biometric_required: bool,
        procedure_codes: str | list[str] | tuple[str, ...] | None,
        attendance: str,
        city: str,
        district: str,
        state: str,
        doctor: str,
        bed: str,
        appointment_datetime: str,
        same_registration: str,
        cns: str,
        sex: str,
        marital_status: str,
        apac_number: str,
        apac_validity: str,
        unit_id: int | None = None,
    ) -> PatientWriteData:
        """Normaliza a entrada do usuário e monta a carga usada na persistência."""

        cleaned_name = self._normalize_full_name(full_name)
        cleaned_document = document_id.strip()
        cleaned_medical_record = medical_record.strip()
        cleaned_attendance = attendance.strip()
        cleaned_city = city.strip()
        cleaned_district = district.strip()
        cleaned_state = state.strip()
        cleaned_doctor = doctor.strip()
        cleaned_bed = bed.strip()
        cleaned_appointment_datetime = appointment_datetime.strip()
        cleaned_same_registration = same_registration.strip()
        cleaned_cns = cns.strip()
        cleaned_sex = sex.strip()
        cleaned_marital_status = marital_status.strip()
        cleaned_apac_number = apac_number.strip()
        cleaned_apac_validity = apac_validity.strip()
        cleaned_birth_date = normalize_birth_date_input(birth_date)
        cleaned_phone = phone.strip()
        cleaned_notes = notes.strip()
        cleaned_biometric = biometric_sample.strip()
        cleaned_photo = self._normalize_photo_data(photo_data)
        cleaned_procedure_codes = self._normalize_procedure_codes(procedure_codes)

        if not cleaned_name:
            raise ValueError("Informe o nome completo do paciente.")
        if not cleaned_document:
            raise ValueError("Informe o documento do paciente.")

        self._validate_fields(
            full_name=cleaned_name,
            document_id=cleaned_document,
            medical_record=cleaned_medical_record,
            birth_date=cleaned_birth_date,
            phone=cleaned_phone,
            notes=cleaned_notes,
            biometric_sample=cleaned_biometric,
            biometric_required=biometric_required,
            print_fields=(
                cleaned_attendance,
                cleaned_city,
                cleaned_district,
                cleaned_state,
                cleaned_doctor,
                cleaned_bed,
                cleaned_appointment_datetime,
                cleaned_same_registration,
                cleaned_cns,
                cleaned_sex,
                cleaned_marital_status,
                cleaned_apac_number,
                cleaned_apac_validity,
            ),
        )
        self._validate_procedure_codes(cleaned_procedure_codes)

        biometric_template = current_biometric_template
        if cleaned_biometric:
            biometric_template = self._enroll_biometrics(cleaned_biometric)

        stored_photo = cleaned_photo or current_photo_data

        return PatientWriteData(
            full_name=cleaned_name,
            document_id=cleaned_document,
            medical_record=cleaned_medical_record,
            attendance=cleaned_attendance,
            city=cleaned_city,
            district=cleaned_district,
            state=cleaned_state,
            doctor=cleaned_doctor,
            bed=cleaned_bed,
            appointment_datetime=cleaned_appointment_datetime,
            same_registration=cleaned_same_registration,
            cns=cleaned_cns,
            sex=cleaned_sex,
            marital_status=cleaned_marital_status,
            apac_number=cleaned_apac_number,
            apac_validity=cleaned_apac_validity,
            birth_date=cleaned_birth_date,
            phone=cleaned_phone,
            notes=cleaned_notes,
            biometric_template=biometric_template,
            photo_data=stored_photo,
            procedure_codes=cleaned_procedure_codes,
            unit_id=unit_id,
        )

    @staticmethod
    def _normalize_procedure_codes(
        procedure_codes: str | list[str] | tuple[str, ...] | None,
    ) -> tuple[str, ...]:
        """Normaliza a seleção de códigos de procedimentos."""
        if procedure_codes is None:
            raw_codes: tuple[str, ...] | list[str] = ()
        elif isinstance(procedure_codes, str):
            raw_codes = procedure_codes.split(",")
        else:
            raw_codes = procedure_codes

        selected: list[str] = []
        seen: set[str] = set()
        for raw_code in raw_codes:
            code = str(raw_code).strip()
            if not code or code in seen:
                continue
            selected.append(code)
            seen.add(code)
        return tuple(selected)

    def _validate_procedure_codes(self, procedure_codes: tuple[str, ...]) -> None:
        """Valida se os códigos selecionados existem no catálogo local."""
        if not procedure_codes:
            return
        known_codes = {
            procedure.code
            for procedure in self.repository.list_radiotherapy_procedures()
        }
        unknown_codes = [code for code in procedure_codes if code not in known_codes]
        if unknown_codes:
            raise ValueError("Procedimento de radioterapia inválido.")

    @staticmethod
    def _normalize_photo_data(photo_data: str) -> str:
        """Valida e normaliza a foto capturada no navegador."""

        clean = (photo_data or "").strip()
        if not clean:
            return ""
        prefix = "data:image/jpeg;base64,"
        if not clean.startswith(prefix):
            raise ValueError("A foto do paciente deve estar em JPEG.")
        encoded = clean[len(prefix) :]
        try:
            payload = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError("A foto do paciente está inválida.") from error
        if len(payload) > MAX_PATIENT_PHOTO_BYTES:
            raise ValueError("A foto do paciente excede o limite permitido.")
        try:
            jpeg = PatientService._clean_jpeg(payload)
        except (OSError, ValueError, OverflowError, RuntimeError) as error:
            raise ValueError("A foto do paciente deve ser um JPEG válido de até 1024 × 1024 pixels.") from error
        if len(jpeg) > MAX_PATIENT_PHOTO_BYTES:
            raise ValueError("A foto do paciente excede o limite permitido.")
        return prefix + base64.b64encode(jpeg).decode("ascii")

    @staticmethod
    def _clean_jpeg(payload: bytes) -> bytes:
        """Decodifica apenas JPEG limitado e descarta metadados da captura."""
        if not payload.startswith(b"\xff\xd8") or payload.find(b"\xff\xd9") != len(payload) - 2:
            raise ValueError("JPEG incompleto ou com dados adicionais.")
        height, width, _, _ = simplejpeg.decode_jpeg_header(payload, strict=True)
        if not (1 <= height <= 1024 and 1 <= width <= 1024):
            raise ValueError("Dimensões inválidas.")
        pixels = simplejpeg.decode_jpeg(payload, colorspace="RGB", strict=True)
        return simplejpeg.encode_jpeg(pixels, quality=85, colorspace="RGB")

    @staticmethod
    def _normalize_full_name(full_name: str) -> str:
        """Padroniza nomes próprios com inicial maiúscula em cada palavra."""

        return " ".join(
            word[:1].upper() + word[1:].lower()
            for word in full_name.strip().split()
        )

    @staticmethod
    def _validate_fields(
        *,
        full_name: str,
        document_id: str,
        medical_record: str,
        birth_date: str,
        phone: str,
        notes: str,
        biometric_sample: str,
        biometric_required: bool,
        print_fields: tuple[str, ...],
    ) -> None:
        """Centraliza limites de tamanho e regras biométricas compartilhadas entre criação e atualização."""

        if len(full_name) > MAX_NAME_LENGTH:
            raise ValueError("O nome do paciente excede o limite permitido.")
        if len(document_id) > MAX_DOCUMENT_LENGTH:
            raise ValueError("O documento excede o limite permitido.")
        if len(medical_record) > MAX_MEDICAL_RECORD_LENGTH:
            raise ValueError("O prontuário excede o limite permitido.")
        if any(len(value) > MAX_PATIENT_PRINT_FIELD_LENGTH for value in print_fields):
            raise ValueError("Os dados da ficha de impressão excedem o limite permitido.")
        if len(birth_date) > MAX_BIRTH_DATE_LENGTH:
            raise ValueError("A data de nascimento excede o limite permitido.")
        if len(phone) > MAX_PHONE_LENGTH:
            raise ValueError("O telefone excede o limite permitido.")
        if len(notes) > MAX_NOTES_LENGTH:
            raise ValueError("As observações excedem o limite permitido.")
        if biometric_required and not biometric_sample:
            raise ValueError("Informe a amostra biométrica do paciente.")
        if len(biometric_sample) > MAX_BIOMETRIC_SAMPLE_LENGTH:
            raise ValueError("A amostra biométrica excede o limite permitido.")

    def _stage_receipts_for_removal(self, records, staged: list[tuple[Path, Path]]) -> None:
        """Registra cada deslocamento para permitir compensação inclusive no meio do lote."""
        for record in records:
            self._stage_receipt(record.exported_file, staged)

    def _stage_receipt(self, stored: str, staged: list[tuple[Path, Path]]) -> None:
        path = self.receipt_archive.resolve_receipt_path(stored)
        if path is None or not path.is_file():
            return
        pending = path.with_suffix(path.suffix + ".pending-delete")
        if pending.exists() or pending.is_symlink():
            raise FileExistsError("Há comprovantes aguardando conferência.")
        path.rename(pending)
        staged.append((path, pending))

    @staticmethod
    def _restore_staged_receipts(staged_receipts: list[tuple[Path, Path]]) -> None:
        """Restaura os comprovantes temporariamente movidos quando a anonimização falha."""

        for original_path, staged_path in reversed(staged_receipts):
            if staged_path.exists():
                staged_path.replace(original_path)

    @staticmethod
    def _delete_staged_receipts(staged_receipts: list[tuple[Path, Path]]) -> None:
        """Apaga definitivamente os comprovantes movidos após a anonimização ser concluída."""

        for _, staged_path in staged_receipts:
            if staged_path.exists():
                staged_path.unlink()
