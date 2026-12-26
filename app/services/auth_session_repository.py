"""Persistência e gestão do ciclo de vida das sessões autenticadas."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from pathlib import Path

from app.config import DATABASE_PATH
from app.database import get_connection
from app.models import Session, User
from app.services import access_policy
from app.services.auth_common import (
    AuthenticatedSession,
    SESSION_STAGE_ACTIVE,
    SESSION_STAGE_MFA_PENDING,
    _as_timestamp,
    _now_utc,
    _parse_timestamp,
)
from app.services.auth_security import AuthSecurityService
from app.services.auth_user_repository import AuthUserRepository


class AuthSessionRepository:
    """Armazena sessões, atualiza a expiração por inatividade e recompõe o contexto autenticado."""

    def __init__(
        self,
        database_path: Path = DATABASE_PATH,
        *,
        security: AuthSecurityService,
        user_repository: AuthUserRepository,
        session_idle_minutes: int,
        session_absolute_minutes: int,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.database_path = database_path
        self.security = security
        self.user_repository = user_repository
        self.session_idle_minutes = max(1, int(session_idle_minutes))
        self.session_absolute_minutes = max(1, int(session_absolute_minutes))

    def create_session(
        self,
        *,
        user: User,
        auth_stage: str = SESSION_STAGE_ACTIVE,
        context_hash: str = "",
    ) -> tuple[str, Session]:
        """Cria uma sessão.

        ``auth_stage`` permite criar a sessão já em ``mfa_pending`` quando o segundo
        fator ainda não foi confirmado — neste estágio a sessão não carrega permissões.
        """
        token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(24)
        token_digest = self.security.hash_session_token(token)
        now = _now_utc()
        expires_at = self._calculate_expiration(created_at=now, last_seen_at=now)

        with get_connection(database_path=self.database_path) as connection:
            connection.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (user.id,))
            connection.execute(
                "DELETE FROM sessions WHERE user_id = %s",
                (user.id,),
            )
            cursor = connection.execute(
                """
                INSERT INTO sessions (
                    user_id,
                    token_digest,
                    csrf_token,
                    created_at,
                    last_seen_at,
                    expires_at,
                    auth_stage, context_hash
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    user.id,
                    token_digest,
                    csrf_token,
                    _as_timestamp(now),
                    _as_timestamp(now),
                    _as_timestamp(expires_at),
                    auth_stage, context_hash,
                ),
            )
            session = self._row_to_session(cursor.fetchone())
        return token, session

    def revoke_all_sessions(self) -> None:
        """Encerra todas as sessões, inclusive a do administrador solicitante."""
        with get_connection(database_path=self.database_path) as connection:
            connection.execute("DELETE FROM sessions")

    def is_current(self, token: str, check: str, context_hash: str) -> bool:
        """Consulta de revogação sem renovar prazos por atividade automática da aba."""
        if not token or not check or not check.isascii() or len(check) > 128:
            return False
        with get_connection(self.database_path) as db:
            row = db.execute("""
                SELECT u.username, u.role, u.unit_id FROM sessions s JOIN users u ON s.user_id = u.id
                WHERE s.token_digest = %s AND s.csrf_token = %s AND s.context_hash = %s
                  AND u.is_active AND s.expires_at > %s
            """, (self.security.hash_session_token(token), check, context_hash, _as_timestamp())).fetchone()
        if row and not access_policy.allowed(row["username"], row["role"], row["unit_id"]):
            self.destroy_session(token)
            return False
        return bool(row)

    def get_authenticated_session(self, token: str | None) -> AuthenticatedSession | None:
        """Obtém a sessão autenticada."""
        if not token:
            return None

        self.cleanup_expired_sessions()
        token_digest = self.security.hash_session_token(token)
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                """
                SELECT
                    sessions.id AS session_id,
                    sessions.user_id AS session_user_id,
                    sessions.token_digest AS session_token_digest,
                    sessions.csrf_token AS session_csrf_token,
                    sessions.created_at AS session_created_at,
                    sessions.last_seen_at AS session_last_seen_at,
                    sessions.expires_at AS session_expires_at,
                    sessions.auth_stage AS session_auth_stage,
                    sessions.context_hash AS session_context_hash,
                    sessions.reauthenticated_at AS session_reauthenticated_at,
                    sessions.reauthenticated_until AS session_reauthenticated_until,
                    sessions.reauth_scope AS session_reauth_scope,
                    sessions.reauth_reason_hash AS session_reauth_reason_hash,
                    sessions.reauth_target_id AS session_reauth_target_id,
                    users.id AS user_id,
                    users.username AS user_username,
                    users.role AS user_role,
                    users.is_active AS user_is_active,
                    users.unit_id AS user_unit_id,
                    users.created_at AS user_created_at,
                    users.updated_at AS user_updated_at
                FROM sessions
                INNER JOIN users ON users.id = sessions.user_id
                WHERE sessions.token_digest = %s AND users.is_active = TRUE
                LIMIT 1
                """,
                (token_digest,),
            ).fetchone()
        if row is None:
            return None

        session = self._row_to_session(row, prefix="session_")
        created_at = _parse_timestamp(session.created_at)
        now = _now_utc()
        expires_at = self._calculate_expiration(created_at=created_at, last_seen_at=now)
        with get_connection(database_path=self.database_path) as connection:
            updated = connection.execute(
                """
                UPDATE sessions
                SET last_seen_at = %s, expires_at = %s
                WHERE id = %s AND token_digest = %s AND expires_at > %s
                RETURNING *
                """,
                (_as_timestamp(now), _as_timestamp(expires_at), session.id, token_digest, _as_timestamp(now)),
            ).fetchone()
        refreshed = self._row_to_session(updated) if updated else None
        if refreshed is None:
            return None
        user = self.user_repository.row_to_user(row, prefix="user_")
        return AuthenticatedSession(user=user, session=refreshed, token=token)

    def get_session_by_id(self, session_id: int | None) -> Session | None:
        """Obtém a sessão pelo identificador."""
        if session_id is None:
            return None
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM sessions WHERE id = %s LIMIT 1",
                (session_id,),
            ).fetchone()
        return self._row_to_session(row) if row else None

    def touch_session(self, session: Session) -> None:
        """Atualiza uma sessão."""
        now = _now_utc()
        created_at = _parse_timestamp(session.created_at)
        expires_at = self._calculate_expiration(created_at=created_at, last_seen_at=now)
        with get_connection(database_path=self.database_path) as connection:
            connection.execute(
                """
                UPDATE sessions
                SET last_seen_at = %s, expires_at = %s
                WHERE id = %s
                """,
                (_as_timestamp(now), _as_timestamp(expires_at), session.id),
            )

    def destroy_session(self, token: str | None) -> None:
        """Encerra a sessão."""
        if not token:
            return
        token_digest = self.security.hash_session_token(token)
        with get_connection(database_path=self.database_path) as connection:
            connection.execute(
                "DELETE FROM sessions WHERE token_digest = %s",
                (token_digest,),
            )

    def revoke_user_sessions(self, user_id: int | None, *, keep_session_id: int | None = None) -> None:
        """Revoga as sessões do usuário."""
        if user_id is None:
            return
        with get_connection(database_path=self.database_path) as connection:
            if keep_session_id is None:
                connection.execute(
                    "DELETE FROM sessions WHERE user_id = %s",
                    (user_id,),
                )
            else:
                connection.execute(
                    "DELETE FROM sessions WHERE user_id = %s AND id != %s",
                    (user_id, keep_session_id),
                )

    def cleanup_expired_sessions(self) -> None:
        """Limpa sessões expiradas ou temporárias."""
        with get_connection(database_path=self.database_path) as connection:
            connection.execute(
                "DELETE FROM sessions WHERE expires_at <= %s",
                (_as_timestamp(),),
            )

    def activate_session(self, session_id: int | None) -> str | None:
        """Troca as credenciais no mesmo comando que confirma o segundo fator."""
        if session_id is None:
            return None
        token = secrets.token_urlsafe(32)
        digest = self.security.hash_session_token(token)
        with get_connection(database_path=self.database_path) as connection:
            activated = connection.execute(
                """
                UPDATE sessions
                SET auth_stage = %s, token_digest = %s, csrf_token = %s,
                    reauthenticated_at = '', reauthenticated_until = '',
                    reauth_scope = '', reauth_reason_hash = '', reauth_target_id = 0
                WHERE id = %s AND auth_stage = %s AND expires_at > %s
                RETURNING user_id
                """,
                (SESSION_STAGE_ACTIVE, digest, secrets.token_urlsafe(24), session_id, SESSION_STAGE_MFA_PENDING,
                 _as_timestamp()),
            ).fetchone()
            self._record_access(connection, activated)
        return token if activated else None

    @staticmethod
    def _record_access(connection, activated) -> None:
        if activated:
            connection.execute("UPDATE users SET access_reference = CURRENT_TIMESTAMP WHERE id = %s", (activated["user_id"],))

    def mark_session_reauthenticated(
        self,
        session: Session,
        *,
        scope: str,
        reason_hash: str,
        window_minutes: int,
        target_id: int = 0,
    ) -> str | None:
        """Concede o escopo à nova credencial, invalidando a anterior na mesma transação."""
        now = _now_utc()
        until = now + timedelta(minutes=max(1, int(window_minutes)))
        token = secrets.token_urlsafe(32)
        digest = self.security.hash_session_token(token)
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                """
                UPDATE sessions
                SET token_digest = %s, csrf_token = %s, reauthenticated_at = %s,
                    reauthenticated_until = %s, reauth_scope = %s,
                    reauth_reason_hash = %s, reauth_target_id = %s
                WHERE id = %s AND token_digest = %s AND auth_stage = %s AND expires_at > %s
                RETURNING id
                """,
                (digest, secrets.token_urlsafe(24), _as_timestamp(now), _as_timestamp(until),
                 scope.strip()[:64], reason_hash, max(0, int(target_id)), session.id,
                 session.token_digest, SESSION_STAGE_ACTIVE, _as_timestamp(now)),
            ).fetchone()
        return token if row else None

    def clear_session_reauthentication(self, session_id: int | None) -> Session | None:
        """Limpa o estado de reautenticação da sessão."""
        if session_id is None:
            return None
        with get_connection(database_path=self.database_path) as connection:
            connection.execute(
                """
                UPDATE sessions
                SET reauthenticated_at = '', reauthenticated_until = '',
                    reauth_scope = '', reauth_reason_hash = '', reauth_target_id = 0
                WHERE id = %s
                """,
                (session_id,),
            )
        return self.get_session_by_id(session_id)

    def _calculate_expiration(self, *, created_at: datetime, last_seen_at: datetime) -> datetime:
        """Calcula a expiração da sessão."""
        idle_expiration = last_seen_at + timedelta(minutes=self.session_idle_minutes)
        absolute_expiration = created_at + timedelta(minutes=self.session_absolute_minutes)
        return min(idle_expiration, absolute_expiration)

    def _row_to_session(self, row, *, prefix: str = "") -> Session:
        """Converte uma linha do banco em sessão."""
        def field(name: str):
            return row[f"{prefix}{name}"]

        return Session(
            id=field("id"),
            user_id=field("user_id"),
            token_digest=field("token_digest"),
            csrf_token=field("csrf_token"),
            created_at=field("created_at"),
            last_seen_at=field("last_seen_at"),
            expires_at=field("expires_at"),
            auth_stage=field("auth_stage") or "",
            context_hash=field("context_hash") or "",
            reauthenticated_at=field("reauthenticated_at") or "",
            reauthenticated_until=field("reauthenticated_until") or "",
            reauth_scope=field("reauth_scope") or "",
            reauth_reason_hash=field("reauth_reason_hash") or "",
            reauth_target_id=int(field("reauth_target_id") or 0),
        )
