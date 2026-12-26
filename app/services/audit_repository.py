"""Persistência da trilha de auditoria."""

from __future__ import annotations

import hmac
from pathlib import Path

from app.config import DATABASE_PATH
from app.database import get_connection
from app.services.audit_integrity import AuditIntegrityService
from app.services.auth_common import _as_timestamp
from app.models import AuditLog


class AuditLogRepository:
    """Centraliza o acesso aos eventos de auditoria armazenados no banco."""

    def __init__(self, database_path: Path = DATABASE_PATH) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.database_path = database_path

    def append_log(
        self,
        *,
        integrity: AuditIntegrityService,
        actor_user_id: int | None,
        action: str,
        entity_type: str,
        entity_id: int | None,
        status: str,
        route: str,
        source_hash: str,
        metadata_json: str,
    ) -> int:
        """Acrescenta um evento ao log de auditoria."""
        with get_connection(database_path=self.database_path, write_lock=True) as connection:
            created_at = _as_timestamp()
            row = connection.execute(
                """
                SELECT event_hash
                FROM audit_logs
                ORDER BY id DESC
                LIMIT 1
                """
            ).fetchone()
            prev_hash = ((row["event_hash"] if row else "") or "")
            event_hash = integrity.event_hash(
                actor_user_id=actor_user_id,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                status=status,
                route=route,
                source_hash=source_hash,
                metadata_json=metadata_json,
                created_at=created_at,
                prev_hash=prev_hash,
            )
            cursor = connection.execute(
                """
                INSERT INTO audit_logs (
                    actor_user_id,
                    action,
                    entity_type,
                    entity_id,
                    status,
                    route,
                    source_hash,
                    metadata_json,
                    created_at,
                    prev_hash,
                    event_hash
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    actor_user_id,
                    action,
                    entity_type.strip(),
                    entity_id,
                    status.strip() or "success",
                    route.strip()[:120],
                    source_hash,
                    metadata_json,
                    created_at,
                    prev_hash,
                    event_hash,
                ),
            )
            inserted = cursor.fetchone()
            return int(inserted["id"])

    def list_logs(self, *, limit: int = 100, offset: int = 0, actor_id: int | None = None) -> list[AuditLog]:
        """Lista os eventos de auditoria persistidos."""
        safe_limit = max(1, min(limit, 200))
        safe_offset = max(0, offset)
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                self._select_logs_sql() +
                " WHERE (%s::integer IS NULL OR audit_logs.actor_user_id = %s)"
                " ORDER BY audit_logs.created_at DESC, audit_logs.id DESC LIMIT %s OFFSET %s",
                (actor_id, actor_id, safe_limit, safe_offset),
            ).fetchall()
        return [self._row_to_log(row) for row in rows]

    def count_logs(self, *, actor_id: int | None = None) -> int:
        """Conta os eventos de auditoria persistidos."""
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM audit_logs WHERE (%s::integer IS NULL OR actor_user_id = %s)",
                (actor_id, actor_id),
            ).fetchone()
        return int(row["total"]) if row else 0

    def get_chain_revision(self) -> int:
        """Obtém a revisão da cadeia."""
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                "SELECT revision FROM audit_chain_state WHERE id = 1"
            ).fetchone()
        return int(row["revision"]) if row else 0

    def ensure_secret_fingerprint(self, secret_fingerprint: str) -> bool:
        """Registra a impressão digital inicial da trilha ou valida compatibilidade com o banco atual."""
        with get_connection(database_path=self.database_path, write_lock=True) as connection:
            row = connection.execute(
                "SELECT secret_fingerprint FROM audit_runtime_state WHERE id = 1"
            ).fetchone()
            stored_fingerprint = self._as_text(row["secret_fingerprint"] if row else "")
            if not stored_fingerprint:
                connection.execute(
                    """
                    INSERT INTO audit_runtime_state (id, secret_fingerprint)
                    VALUES (1, %s)
                    ON CONFLICT(id) DO UPDATE SET secret_fingerprint = excluded.secret_fingerprint
                    """,
                    (secret_fingerprint,),
                )
                return True
        return hmac.compare_digest(stored_fingerprint, secret_fingerprint)

    @staticmethod
    def _as_text(value) -> str:
        if isinstance(value, memoryview):
            return value.tobytes().decode("utf-8")
        if isinstance(value, (bytes, bytearray)):
            return bytes(value).decode("utf-8")
        return str(value or "")

    def get_log(self, log_id: int | None) -> AuditLog | None:
        """Obtém um log."""
        if log_id is None:
            return None
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                self._select_logs_sql() + " WHERE audit_logs.id = %s LIMIT 1",
                (log_id,),
            ).fetchone()
        return self._row_to_log(row) if row else None

    def fetch_chain_rows(self):
        """Carrega as linhas da cadeia."""
        with get_connection(database_path=self.database_path) as connection:
            return connection.execute(
                """
                SELECT *
                FROM audit_logs
                ORDER BY id ASC
                """
            ).fetchall()

    @staticmethod
    def _select_logs_sql() -> str:
        """Monta a consulta SQL dos logs."""
        return """
            SELECT
                audit_logs.id,
                audit_logs.actor_user_id,
                COALESCE(users.username, 'sistema') AS actor_username,
                audit_logs.action,
                audit_logs.entity_type,
                audit_logs.entity_id,
                audit_logs.status,
                audit_logs.route,
                audit_logs.source_hash,
                audit_logs.metadata_json,
                audit_logs.created_at,
                audit_logs.prev_hash,
                audit_logs.event_hash
            FROM audit_logs
            LEFT JOIN users ON users.id = audit_logs.actor_user_id
        """

    @staticmethod
    def _row_to_log(row) -> AuditLog:
        """Converte uma linha do banco em log."""
        return AuditLog(
            id=row["id"],
            actor_user_id=row["actor_user_id"],
            actor_username=row["actor_username"],
            action=row["action"],
            entity_type=row["entity_type"],
            entity_id=row["entity_id"],
            status=row["status"],
            route=row["route"],
            source_hash=row["source_hash"],
            metadata_json=row["metadata_json"],
            created_at=row["created_at"],
            prev_hash=row["prev_hash"],
            event_hash=row["event_hash"],
        )
