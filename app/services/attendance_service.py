"""Casos de uso de confirmação de presença para o sistema web interno."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from app.config import (
    APP_ALLOW_MOCK_BIOMETRICS,
    APP_ENV,
    DATABASE_PATH,
    DEFAULT_PAGE_SIZE,
    EXPORTS_DIR,
    MAX_BIOMETRIC_SAMPLE_LENGTH,
    MAX_NOTES_LENGTH,
)
from app.database import DatabaseError, ensure_runtime_paths
from app.models import AttendanceRecord, Patient
from app.services.attendance_receipts import AttendanceReceiptArchive
from app.services.attendance_repository import AttendanceRecordWriteData, AttendanceRepository
from app.services.auth_common import _as_timestamp
from app.services.biometric import (
    BiometricProvider,
    BiometricTemplate,
    BiometricDeviceUnavailableError,
    BiometricVerification,
    ensure_biometric_provider_allowed,
    resolve_biometric_provider,
)
from app.services.data_protection import DataProtector
from app.services.patient_repository import PatientRepository


class AttendanceService:
    """Coordena verificação biométrica, persistência do registro e geracao do comprovante."""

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
        self.patient_repository = PatientRepository(
            database_path=self.database_path,
            data_protector=self.data_protector,
        )
        self.receipt_archive = AttendanceReceiptArchive(
            exports_dir=self.exports_dir,
            data_protector=self.data_protector,
        )
        self.repository = AttendanceRepository(
            database_path=self.database_path,
            data_protector=self.data_protector,
            receipt_archive=self.receipt_archive,
        )
        if initialize_runtime:
            self.initialize_runtime()

    def initialize_runtime(self) -> None:
        """Inicializa diretórios, esquema e migrações usados pelo fluxo de presença."""

        ensure_runtime_paths(database_path=self.database_path, exports_dir=self.exports_dir)
        self.patient_repository.initialize_storage()
        self.repository.initialize_storage()

    def list_records(
        self,
        *,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
        viewer_unit_id: int | None = None,
    ) -> list[AttendanceRecord]:
        """Lista os registros."""
        return self.repository.list_records(
            limit=limit,
            offset=offset,
            viewer_unit_id=viewer_unit_id,
        )

    def count_records(self, *, viewer_unit_id: int | None = None) -> int:
        """Conta os registros de presença armazenados."""
        return self.repository.count_records(viewer_unit_id=viewer_unit_id)

    def list_patient_records(
        self,
        *,
        patient_id: int,
        period: str = "all",
        reference: str = "",
    ) -> list[AttendanceRecord]:
        """Lista os registros do paciente."""
        start_at, end_at = self._resolve_period_range(period=period, reference=reference)
        return self.repository.list_patient_records(
            patient_id=patient_id,
            start_at=start_at,
            end_at=end_at,
            limit=None,
        )

    def page_patient_records(
        self,
        *,
        patient_id: int,
        period: str = "all",
        reference: str = "",
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
    ) -> tuple[list[AttendanceRecord], int]:
        """Retorna uma página de registros do paciente."""
        start_at, end_at = self._resolve_period_range(period=period, reference=reference)
        return (
            self.repository.list_patient_records(
                patient_id=patient_id,
                start_at=start_at,
                end_at=end_at,
                limit=limit,
                offset=offset,
            ),
            self.repository.count_patient_records(
                patient_id=patient_id,
                start_at=start_at,
                end_at=end_at,
            ),
        )

    def count_patient_records(
        self,
        *,
        patient_id: int,
        period: str = "all",
        reference: str = "",
    ) -> int:
        """Conta os registros de presença de um paciente dentro do filtro selecionado."""
        start_at, end_at = self._resolve_period_range(period=period, reference=reference)
        return self.repository.count_patient_records(
            patient_id=patient_id,
            start_at=start_at,
            end_at=end_at,
        )

    def _verify_biometrics(
        self,
        cleaned_biometric: str,
        stored_template: str,
    ) -> BiometricVerification:
        """Confere a amostra contra o template guardado, distinguindo recusa de falha do leitor.

        O contrato proíbe ``verify`` de levantar exceção (docs/integracao-biometrica.md,
        seção 4.4), então um leitor morto chega aqui como recusa comum. Sem a distinção,
        a recepção recebe "tente novamente" e insiste indefinidamente com o paciente na
        fila, sem ninguém descobrir que o sensor caiu.
        """
        template = BiometricTemplate.from_json(stored_template)
        verification = self.biometric_provider.verify(cleaned_biometric, template)
        if verification.matched:
            return verification
        if not verification.device_available:
            raise BiometricDeviceUnavailableError(
                "Leitor biométrico indisponível. Acione o suporte técnico — "
                "não é problema da digital do paciente."
            )
        raise ValueError("Falha na validação biométrica. Tente novamente.")

    def register_attendance(
        self,
        *,
        patient_id: int,
        biometric_sample: str,
        notes: str = "",
    ) -> AttendanceRecord:
        """Valida a amostra biométrica, persiste o registro de presença e exporta o comprovante."""

        cleaned_biometric = biometric_sample.strip()
        cleaned_notes = notes.strip()
        if not cleaned_biometric:
            raise ValueError("Informe a amostra biométrica para validar a presença.")
        if len(cleaned_biometric) > MAX_BIOMETRIC_SAMPLE_LENGTH:
            raise ValueError("A amostra biométrica excede o limite permitido.")
        if len(cleaned_notes) > MAX_NOTES_LENGTH:
            raise ValueError("As observações excedem o limite permitido.")

        # A-01: segura o lock cooperativo por patient_id durante TODO o ciclo —
        # leitura do paciente, verificação biométrica, INSERT do registro e geração do
        # comprovante. Sem isso, uma remoção concorrente pode anonimizar o paciente entre
        # o get_patient e o create_record, gerando recibo com PII fora do staging.
        with self.patient_repository.patient_operation_lock(patient_id):
            patient = self.patient_repository.get_patient(patient_id)
            if patient is None:
                raise ValueError("Paciente não encontrado.")
            assert patient.id is not None
            if not patient.biometric_template:
                raise ValueError("O paciente selecionado ainda não possui biometria cadastrada.")

            verification = self._verify_biometrics(
                cleaned_biometric, patient.biometric_template
            )

            record_data = AttendanceRecordWriteData(
                patient_id=patient.id,
                check_in_at=_as_timestamp(),
                biometric_score=verification.score,
                biometric_mode=verification.provider,
                status="CONFIRMADO",
                notes=cleaned_notes,
            )
            record_id = self.repository.create_record(record_data)
            exported_file: Path | None = None
            try:
                exported_file = self.receipt_archive.export_receipt(
                    record_id=record_id,
                    patient=patient,
                    check_in_at=record_data.check_in_at,
                    notes=cleaned_notes,
                    biometric_mode=verification.provider,
                    biometric_score=verification.score,
                )
                self.repository.set_exported_file(
                    record_id,
                    self.receipt_archive.to_stored_receipt_path(exported_file),
                )
            except (OSError, RuntimeError, ValueError, DatabaseError) as error:
                self._rollback_failed_attendance(record_id, exported_file)
                raise RuntimeError(
                    "Não foi possível gerar o comprovante do atendimento."
                ) from error

            record = self.get_record(record_id)
            if record is None:
                raise RuntimeError("Não foi possível recuperar o registro criado.")
            return record

    def get_record(
        self,
        record_id: int,
        *,
        viewer_unit_id: int | None = None,
    ) -> AttendanceRecord | None:
        """Obtém um registro."""
        return self.repository.get_record(record_id, viewer_unit_id=viewer_unit_id)

    def read_receipt(self, exported_file: str) -> str:
        """Le comprovante."""
        return self.receipt_archive.read_receipt(exported_file)

    def resolve_receipt_path(self, exported_file: str) -> Path | None:
        """Resolve comprovante caminho."""
        return self.receipt_archive.resolve_receipt_path(exported_file)

    def _rollback_failed_attendance(
        self,
        record_id: int,
        exported_file: Path | None,
    ) -> None:
        """Limpa o arquivo parcial e remove o registro quando o comprovante falha."""

        if exported_file is not None and exported_file.exists():
            exported_file.unlink()
        self.repository.delete_record(record_id)

    def _resolve_period_range(self, *, period: str, reference: str) -> tuple[str, str]:
        """Resolve period intervalo."""
        clean_period = (period or "all").strip().lower() or "all"
        clean_reference = (reference or "").strip()
        if clean_period == "all":
            return "", ""
        if clean_period == "week":
            if len(clean_reference) != 8 or clean_reference[4:6] != "-W":
                raise ValueError("Semana inválida. Use o formato AAAA-Wss.")
            year = int(clean_reference[:4])
            week = int(clean_reference[-2:])
            start = datetime.fromisocalendar(year, week, 1)
            end = start + timedelta(days=7)
            return self._format_range_boundary(start), self._format_range_boundary(end)
        if clean_period == "month":
            if len(clean_reference) != 7 or clean_reference[4] != "-":
                raise ValueError("Mês inválido. Use o formato AAAA-MM.")
            year = int(clean_reference[:4])
            month = int(clean_reference[-2:])
            start = datetime(year, month, 1)
            end = datetime(year + (1 if month == 12 else 0), 1 if month == 12 else month + 1, 1)
            return self._format_range_boundary(start), self._format_range_boundary(end)
        if clean_period == "year":
            if len(clean_reference) != 4 or not clean_reference.isdigit():
                raise ValueError("Ano inválido. Use o formato AAAA.")
            year = int(clean_reference)
            start = datetime(year, 1, 1)
            end = datetime(year + 1, 1, 1)
            return self._format_range_boundary(start), self._format_range_boundary(end)
        raise ValueError("Período inválido. Use all, week, month ou year.")

    @staticmethod
    def _format_range_boundary(value: datetime) -> str:
        """Formata intervalo boundary."""
        return _as_timestamp(value)

    @staticmethod
    def build_receipt_content(
        *,
        record_id: int,
        patient: Patient,
        check_in_at: str,
        notes: str,
        biometric_mode: str,
        biometric_score: float,
    ) -> str:
        """Monta o conteúdo do comprovante."""
        return AttendanceReceiptArchive.build_receipt_content(
            record_id=record_id,
            patient=patient,
            check_in_at=check_in_at,
            notes=notes,
            biometric_mode=biometric_mode,
            biometric_score=biometric_score,
        )
