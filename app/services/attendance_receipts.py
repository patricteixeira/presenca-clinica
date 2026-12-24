"""Utilitários do arquivo de comprovantes de confirmação de presença."""

from __future__ import annotations

from pathlib import Path

from app.config import APP_TITLE, EXPORTS_DIR
from app.formatting import format_datetime_pt_br
from app.models import Patient
from app.services.auth_common import _parse_timestamp
from app.services.data_protection import DataProtectionError, DataProtector


class ReceiptNotFoundError(FileNotFoundError):
    """Indica que o comprovante referenciado não está acessível no arquivo esperado."""


class AttendanceReceiptArchive:
    """Monta, grava, le e migra comprovantes de forma independente da persistência dos registros."""

    def __init__(
        self,
        exports_dir: Path = EXPORTS_DIR,
        *,
        data_protector: DataProtector | None = None,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.exports_dir = exports_dir
        self.data_protector = data_protector or DataProtector()

    def export_receipt(
        self,
        *,
        record_id: int,
        patient: Patient,
        check_in_at: str,
        notes: str,
        biometric_mode: str,
        biometric_score: float,
    ) -> Path:
        """Grava o comprovante criptografado na pasta de exportacao separada por dia."""

        day_folder = self.exports_dir / self._day_folder_name(check_in_at)
        day_folder.mkdir(parents=True, exist_ok=True)
        file_name = f"presenca_{record_id:08d}.brec"
        file_path = day_folder / file_name
        content = self.build_receipt_content(
            record_id=record_id,
            patient=patient,
            check_in_at=check_in_at,
            notes=notes,
            biometric_mode=biometric_mode,
            biometric_score=biometric_score,
        )
        encrypted_payload = self.data_protector.encrypt_file_payload(
            content.encode("utf-8"),
            purpose="receipt.content",
        )
        file_path.write_bytes(encrypted_payload)
        return file_path

    def to_stored_receipt_path(self, file_path: Path) -> str:
        """Converte o valor atual para stored comprovante caminho."""
        resolved_exports_dir = self.exports_dir.resolve()
        resolved_file_path = file_path.resolve()
        try:
            return resolved_file_path.relative_to(resolved_exports_dir).as_posix()
        except ValueError:
            raise ReceiptNotFoundError("Comprovante fora da pasta de exportação.")

    def read_receipt(self, exported_file: str) -> str:
        """Le e descriptografa um comprovante armazenado quando ele existe em disco."""

        if not exported_file:
            raise ReceiptNotFoundError("Comprovante não encontrado.")
        path = self.resolve_receipt_path(exported_file)
        if path is None:
            raise ReceiptNotFoundError("Comprovante não encontrado.")
        if not path.is_file():
            raise ReceiptNotFoundError("Comprovante não encontrado.")
        payload = path.read_bytes()
        try:
            decrypted = self.data_protector.decrypt_file_payload(
                payload,
                purpose="receipt.content",
            )
            return decrypted.decode("utf-8")
        except (DataProtectionError, UnicodeDecodeError) as error:
            raise ReceiptNotFoundError(
                "Comprovante indisponivel para leitura segura."
            ) from error

    def resolve_receipt_path(self, stored_value: str | None) -> Path | None:
        """Resolve comprovante caminho."""
        if not stored_value:
            return None
        candidate = Path(stored_value)
        resolved_exports_dir = self.exports_dir.resolve()
        if candidate.is_absolute():
            resolved_candidate = candidate.resolve()
            try:
                resolved_candidate.relative_to(resolved_exports_dir)
                return resolved_candidate
            except ValueError:
                parts = (candidate.parent.name, candidate.name)
                if any(part in {"", ".", ".."} for part in parts):
                    return None
                portable_candidate = (self.exports_dir / parts[0] / parts[1]).resolve()
                try:
                    portable_candidate.relative_to(resolved_exports_dir)
                except ValueError:
                    return None
                return portable_candidate
        resolved_path = (self.exports_dir / candidate).resolve()
        try:
            resolved_path.relative_to(resolved_exports_dir)
        except ValueError:
            return None
        return resolved_path

    def normalize_stored_receipt_path(self, stored_value: str | None) -> str:
        """Migra comprovantes legados em texto puro para o formato criptografado .brec quando necessário."""

        if not stored_value:
            return ""
        if self.data_protector.is_encrypted_text(stored_value):
            decrypted_path = self.data_protector.decrypt_text(
                stored_value,
                purpose="attendance_record.exported_file",
            ) or ""
            current_path = Path(decrypted_path)
        else:
            current_path = Path(stored_value)
        resolved_current_path = self.resolve_receipt_path(str(current_path))
        if resolved_current_path is None:
            return ""
        source_path = self._legacy_source_path(current_path, resolved_current_path)
        if not source_path.is_file():
            return self.to_stored_receipt_path(resolved_current_path)
        payload = source_path.read_bytes()
        normalized_payload = self.data_protector.normalize_encrypted_file_payload(
            payload,
            purpose="receipt.content",
        )
        encrypted_path = resolved_current_path.with_suffix(".brec")
        encrypted_path.parent.mkdir(parents=True, exist_ok=True)
        encrypted_path.write_bytes(normalized_payload)
        self._unlink_if_safe(source_path, encrypted_path)
        return self.to_stored_receipt_path(encrypted_path)

    def _legacy_source_path(self, current_path: Path, resolved_path: Path) -> Path:
        if current_path.exists():
            resolved_candidate = current_path.resolve()
            try:
                resolved_candidate.relative_to(self.exports_dir.resolve())
            except ValueError:
                return resolved_path
            return resolved_candidate
        return resolved_path

    def _unlink_if_safe(self, source_path: Path, encrypted_path: Path) -> None:
        if source_path == encrypted_path or not source_path.exists():
            return
        try:
            source_path.relative_to(self.exports_dir.resolve())
        except ValueError:
            return
        source_path.unlink()

    @staticmethod
    def _day_folder_name(check_in_at: str) -> str:
        """Monta o nome da pasta diária."""
        try:
            return _parse_timestamp(check_in_at).astimezone().strftime("%Y-%m-%d")
        except ValueError:
            return check_in_at.split("T", 1)[0].split(" ", 1)[0]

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
        """Monta o corpo legível do comprovante exibido nas pré-visualizações e na leitura completa."""

        display_check_in_at = format_datetime_pt_br(check_in_at)
        return "\n".join(
            [
                "SISTEMA DE REGISTRO DE PRESENÇA COM ASSINATURA DIGITAL",
                APP_TITLE,
                "",
                f"Registro: {record_id}",
                f"Paciente: {patient.full_name}",
                f"Documento: {patient.document_id}",
                f"Prontuário: {patient.medical_record or 'sem prontuário'}",
                f"Data e hora do atendimento: {display_check_in_at}",
                "Status: Presença confirmada",
                f"Método de autenticação: {biometric_mode}",
                f"Índice de confiança: {biometric_score:.2f}",
                "",
                "Observações:",
                notes or "Nenhuma observação registrada.",
                "",
                "Comprovante gerado automaticamente pelo sistema.",
            ]
        )
