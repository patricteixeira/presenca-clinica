"""Utilitários do arquivo de comprovantes de confirmação de presença."""

from __future__ import annotations

import os
import tempfile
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
        if day_folder.resolve().parent != self.exports_dir.resolve():
            raise ValueError("Diretório de comprovantes inválido.")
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
        descriptor = os.open(file_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        try:
            self._write(descriptor, encrypted_payload)
        except BaseException:
            file_path.unlink(missing_ok=True)
            raise
        return file_path

    @staticmethod
    def _write(descriptor: int, data: bytes) -> None:
        with os.fdopen(descriptor, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())

    @staticmethod
    def _read(path: Path) -> bytes:
        with path.open("rb") as stream:
            payload = stream.read(262145)
        if len(payload) > 262144:
            raise ReceiptNotFoundError("Comprovante acima do limite permitido.")
        return payload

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
        payload = self._read(path)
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

    def read_for_record(self, stored: str, record_id: int | None) -> str:
        """Recusa um arquivo íntegro que pertença a outro registro."""
        content = self.read_receipt(stored)
        if not record_id or content.splitlines()[3:4] != [f"Registro: {record_id}"]:
            raise ReceiptNotFoundError("Vínculo do comprovante não confirmado.")
        return content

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
        payload = self._read(source_path)
        normalized_payload = self.data_protector.normalize_encrypted_file_payload(
            payload,
            purpose="receipt.content",
        )
        encrypted_path = resolved_current_path.with_suffix(".brec")
        encrypted_path.parent.mkdir(parents=True, exist_ok=True)
        self._replace_file(encrypted_path, normalized_payload)
        self._unlink_if_safe(source_path, encrypted_path)
        return self.to_stored_receipt_path(encrypted_path)

    def _replace_file(self, path: Path, payload: bytes) -> None:
        descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".migracao-")
        temporary = Path(name)
        try:
            self._write(descriptor, payload)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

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
        return _parse_timestamp(check_in_at).astimezone().strftime("%Y-%m-%d")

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
                "COMPROVANTE DE PRESENÇA",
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
