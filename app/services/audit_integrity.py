"""Cálculos de hash e validação da cadeia de auditoria."""

from __future__ import annotations

import hashlib
import hmac


class AuditIntegrityService:
    """Calcula hashes da trilha e válida a integridade dos eventos."""

    def __init__(self, *, secret_key: str) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        clean = (secret_key or "").strip()
        if not clean:
            # C-04: sem segredo institucional, qualquer atacante com o código reconstrói os
            # hashes da cadeia de auditoria. Os fallbacks "audit-fallback/fingerprint/chain"
            # eram públicos e devem desaparecer.
            raise RuntimeError(
                "AuditIntegrityService exige APP_SECRET_KEY não-vazia para a cadeia de auditoria."
            )
        self.secret_key = clean

    def hash_source(self, source: str) -> str:
        """Calcula o hash de origem."""
        if not source:
            return ""
        return hmac.new(
            self.secret_key.encode("utf-8"),
            source.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:24]

    def secret_fingerprint(self) -> str:
        """Deriva uma impressão digital estável do segredo usado pela trilha."""
        return hashlib.sha256(f"audit-secret|{self.secret_key}".encode("utf-8")).hexdigest()

    def event_hash(
        self,
        *,
        actor_user_id: int | None,
        action: str,
        entity_type: str,
        entity_id: int | None,
        status: str,
        route: str,
        source_hash: str,
        metadata_json: str,
        created_at: str,
        prev_hash: str,
    ) -> str:
        """Calcula o hash de um evento de auditoria."""
        payload = "|".join(
            [
                str(actor_user_id or ""),
                action.strip(),
                entity_type.strip(),
                str(entity_id or ""),
                status.strip(),
                route.strip()[:120],
                source_hash,
                metadata_json,
                created_at,
                prev_hash,
            ]
        )
        return hmac.new(
            self.secret_key.encode("utf-8"),
            payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def verify_rows(self, rows) -> bool:
        """Verifica a integridade encadeada de uma sequência de eventos de auditoria."""
        previous_hash = ""
        for row in rows:
            expected = self.event_hash(
                actor_user_id=row["actor_user_id"],
                action=row["action"],
                entity_type=row["entity_type"],
                entity_id=row["entity_id"],
                status=row["status"],
                route=row["route"],
                source_hash=row["source_hash"],
                metadata_json=row["metadata_json"],
                created_at=row["created_at"],
                prev_hash=previous_hash,
            )
            # Comparações constant-time mesmo sendo de digests internos: convenção
            # cripto + defesa contra timing oracle se a função for usada em contexto
            # adversário no futuro (M-04).
            stored_prev = (row["prev_hash"] or "").encode("utf-8")
            if not hmac.compare_digest(stored_prev, previous_hash.encode("utf-8")):
                return False
            stored_event = (row["event_hash"] or "").encode("utf-8")
            if not hmac.compare_digest(stored_event, expected.encode("utf-8")):
                return False
            previous_hash = row["event_hash"] or ""
        return True
