"""Serviço de auditoria da aplicação."""

from __future__ import annotations

import hmac
import json
import threading
from pathlib import Path
from typing import Any

from app.config import DATABASE_PATH, DEV_FALLBACK_SECRET_KEY
from app.database import in_operation, init_database
from app.logging_config import get_request_id
from app.models import AuditLog
from app.services.audit_integrity import AuditIntegrityService
from app.services.audit_repository import AuditLogRepository
from app.services.audit_sanitizer import AuditMetadataSanitizer


class AuditIntegrityError(RuntimeError):
    """Indica que a trilha de auditoria não pode ser usada com o segredo atual."""


class AuditService:
    """Coordena sanitizacao, persistência e integridade da trilha de auditoria."""

    def __init__(
        self,
        database_path: Path = DATABASE_PATH,
        *,
        secret_key: str = DEV_FALLBACK_SECRET_KEY,
        initialize_runtime: bool = False,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.database_path = database_path
        self.secret_key = secret_key.strip()
        self.repository = AuditLogRepository(database_path=self.database_path)
        self.sanitizer = AuditMetadataSanitizer()
        self.integrity = AuditIntegrityService(secret_key=self.secret_key)
        self._cache_lock = threading.Lock()
        self._verified_chain_revision: int | None = None
        self._verified_chain_result: bool | None = None
        self._secret_fingerprint_matches: bool | None = None
        if initialize_runtime:
            self.initialize_runtime()

    def initialize_runtime(self) -> None:
        """Inicializa o banco necessário para a trilha de auditoria."""

        init_database(database_path=self.database_path)
        self._secret_fingerprint_matches = self.repository.ensure_secret_fingerprint(
            self.integrity.secret_fingerprint()
        )

    def verify_prepared_runtime(self, fingerprint: str) -> None:
        """Valida a base previamente preparada sem tentar alteração de esquema."""
        self._secret_fingerprint_matches = hmac.compare_digest(self.integrity.secret_fingerprint(), fingerprint)
        self.require_runtime_secret_compatible()
        if not self.verify_chain():
            raise AuditIntegrityError("Trilha inconsistente. Interrompa a inicialização e investigue.")

    def log_event(
        self,
        *,
        actor_user_id: int | None,
        action: str,
        entity_type: str = "",
        entity_id: int | None = None,
        status: str = "success",
        route: str = "",
        source: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> AuditLog:
        """Registra um evento de auditoria."""
        self.require_runtime_secret_compatible()
        if get_request_id():
            metadata = {**(metadata or {}), "request_id": get_request_id()}
        metadata_json = json.dumps(
            self.sanitizer.sanitize_metadata(metadata or {}),
            ensure_ascii=False,
            sort_keys=True,
        )
        source_hash = self.integrity.hash_source(source)
        log_id = self.repository.append_log(
            integrity=self.integrity,
            actor_user_id=actor_user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            status=status,
            route=route,
            source_hash=source_hash,
            metadata_json=metadata_json,
        )
        log = self.get_log(log_id)
        if log is None:
            raise RuntimeError("Não foi possível recuperar o evento de auditoria.")
        if not in_operation():
            self._advance_chain_cache_after_append()
        return log

    def list_logs(self, *, limit: int = 100, offset: int = 0, actor_id: int | None = None) -> list[AuditLog]:
        """Lista os eventos de auditoria persistidos."""
        return self.repository.list_logs(limit=limit, offset=offset, actor_id=actor_id)

    def count_logs(self, *, actor_id: int | None = None) -> int:
        """Conta os eventos de auditoria persistidos."""
        return self.repository.count_logs(actor_id=actor_id)

    def verify_chain(self) -> bool:
        """Verifica a integridade da cadeia de auditoria e reutiliza o cache quando possível."""
        with self._cache_lock:
            return self._verify_current_revision()

    def _verify_current_revision(self) -> bool:
        if not self.is_runtime_secret_compatible():
            self._verified_chain_result = False
            return False
        revision = self.repository.get_chain_revision()
        if (
            self._verified_chain_revision == revision
            and self._verified_chain_result is not None
        ):
            return self._verified_chain_result
        result = self.integrity.verify_rows(self.repository.fetch_chain_rows())
        self._verified_chain_revision = revision
        self._verified_chain_result = result
        return result

    def get_log(self, log_id: int | None) -> AuditLog | None:
        """Obtém um log."""
        return self.repository.get_log(log_id)

    def is_runtime_secret_compatible(self) -> bool:
        """Informa se o segredo atual é compatível com a trilha já persistida."""
        if self._secret_fingerprint_matches is None:
            self.initialize_runtime()
        return bool(self._secret_fingerprint_matches)

    def require_runtime_secret_compatible(self) -> None:
        """Exige compatibilidade do segredo atual antes de continuar usando a trilha."""
        if self.is_runtime_secret_compatible():
            return
        raise AuditIntegrityError(
            "A trilha de auditoria foi criada com outro segredo. "
            "Revise APP_SECRET_KEY antes de continuar."
        )

    def _advance_chain_cache_after_append(self) -> None:
        """Avança o cache da cadeia após uma nova inserção."""
        with self._cache_lock:
            self._update_revision()

    def _update_revision(self) -> None:
        if self._verified_chain_revision is None:
            return
        actual = self.repository.get_chain_revision()
        if actual == self._verified_chain_revision + 1:
            self._verified_chain_revision = actual
            return
        self._verified_chain_revision = None
        self._verified_chain_result = None
