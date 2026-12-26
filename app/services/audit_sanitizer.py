"""Sanitizacao de metadados da trilha de auditoria."""

from __future__ import annotations

from typing import Any


class AuditMetadataSanitizer:
    """Reduz e mascara metadados antes de persisti-los na trilha de auditoria."""

    # Q-05: `reason` saiu da allowlist e entrou nos markers sensíveis. Call sites internos
    # passaram a usar `reason_code` para rótulos curtos pré-definidos (lockout,
    # invalid_credentials, login_csrf). Qualquer chave `reason` em metadata futuro será
    # redigida — fechando o risco de um handler novo enviar motivo em texto livre por
    # engano. `reason_hash` e `reason_length` continuam permitidos para auditoria.
    allowed_metadata_keys = {
        "chain_status",
        "request_id",
        "is_active",
        "operation",
        "password_rotated",
        "permission",
        "reason_code",
        "reason_hash",
        "reason_length",
        "result",
        "role",
        "scope",
    }
    sensitive_metadata_markers = (
        "birth",
        "cns",
        "biometric",
        "cpf",
        "document",
        "email",
        "export",
        "file",
        "medical_record",
        "name",
        "note",
        "password",
        "path",
        "phone",
        "prontuario",
        "reason",
        "same",
        "apac",
        "receipt",
        "rg",
        "sample",
        "secret",
        "template",
        "token",
    )

    def sanitize_metadata(self, metadata: dict[str, Any]) -> dict[str, Any]:
        """Sanitiza metadados."""
        sanitized: dict[str, Any] = {}
        for key, value in metadata.items():
            safe_key = str(key)[:40]
            normalized_key = safe_key.lower().replace("-", "_")
            if self._requires_redaction(normalized_key):
                sanitized[safe_key] = "[redacted]"
                continue
            sanitized[safe_key] = self._sanitize_value(value)
        return sanitized

    def _requires_redaction(self, normalized_key: str) -> bool:
        """Indica se a chave exige redação."""
        return (
            normalized_key not in self.allowed_metadata_keys
            and (
                normalized_key.endswith("_id")
                or any(marker in normalized_key for marker in self.sensitive_metadata_markers)
            )
        )

    @staticmethod
    def _sanitize_value(value: Any) -> Any:
        """Sanitiza valor."""
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return round(value, 4)
        if isinstance(value, str):
            return value[:120]
        if value is None:
            return None
        return str(value)[:120]
