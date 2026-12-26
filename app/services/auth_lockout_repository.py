"""Persistência e políticas de limitação para tentativas de autenticação."""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta
from pathlib import Path

from app.config import DATABASE_PATH
from app.database import get_connection
from app.services.auth_common import _as_timestamp, _now_utc, _parse_timestamp


class AuthLockoutRepository:
    """Armazena contadores de falha e calcula janelas de bloqueio."""

    def __init__(
        self,
        database_path: Path = DATABASE_PATH,
        *,
        secret_key: str,
        login_failure_window_minutes: int,
        login_failure_limit_username: int,
        login_failure_limit_source: int,
        login_lockout_minutes: int,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.database_path = database_path
        clean = (secret_key or "").strip()
        if not clean:
            # C-04: o pepper "auth-throttle" do fallback antigo era trivial — qualquer um com
            # acesso ao dump conseguia reverter o hash de origem dos lockouts.
            raise RuntimeError(
                "AuthLockoutRepository exige APP_SECRET_KEY não-vazia para anonimizar a origem."
            )
        self.secret_key = clean
        self.login_failure_window_minutes = max(1, int(login_failure_window_minutes))
        self.login_failure_limit_username = max(1, int(login_failure_limit_username))
        self.login_failure_limit_source = max(1, int(login_failure_limit_source))
        self.login_lockout_minutes = max(1, int(login_lockout_minutes))

    def register_failed_login(self, username: str, source: str = "") -> str:
        """Registra falha de login."""
        return self.register_failure("login", username, source)

    def register_failed_reauth(self, username: str, source: str = "") -> str:
        """Registra falha de reautenticação."""
        return self.register_failure("reauth", username, source)

    def clear_login_throttles(self, *, username: str = "", source: str = "") -> None:
        """Limpa os controles de limitação de login."""
        self.clear_failures("login", username=username, source=source)

    def clear_reauth_throttles(self, *, username: str = "", source: str = "") -> None:
        """Limpa os controles de limitação da reautenticação."""
        self.clear_failures("reauth", username=username, source=source)

    def cleanup_login_throttles(self) -> None:
        """Limpa controles temporários ou expirados de limitação de login."""
        self._cleanup_throttles()

    def get_locked_until(self, username: str, source: str = "") -> str:
        """Obtém o instante de desbloqueio."""
        return self.locked_until("login", username, source)

    def get_reauth_locked_until(self, username: str, source: str = "") -> str:
        """Obtém o instante de desbloqueio da reautenticação."""
        return self.locked_until("reauth", username, source)

    def retry_after_seconds(self, locked_until: str) -> int:
        """Calcula quantos segundos faltam para o bloqueio expirar."""
        if not locked_until:
            return 0
        remaining = int((_parse_timestamp(locked_until) - _now_utc()).total_seconds())
        return max(0, remaining)

    def register_failure(self, flow: str, username: str, source: str = "") -> str:
        """Registra uma tentativa com falha."""
        now = _now_utc()
        now_text = _as_timestamp(now)
        locked_until_values: list[str] = []
        with get_connection(database_path=self.database_path, write_lock=True) as connection:
            for scope_type, scope_key, failure_limit in self._iter_scopes(flow, username, source):
                row = connection.execute(
                    """
                    SELECT *
                    FROM login_throttles
                    WHERE scope_type = %s AND scope_key = %s
                    LIMIT 1
                    """,
                    (scope_type, scope_key),
                ).fetchone()

                if row is None or self._is_login_window_expired(row["first_failed_at"], now):
                    failure_count = 1
                    first_failed_at = now_text
                else:
                    failure_count = int(row["failure_count"]) + 1
                    first_failed_at = row["first_failed_at"]

                locked_until = ""
                if failure_count >= failure_limit:
                    locked_until = _as_timestamp(
                        now + timedelta(minutes=self.login_lockout_minutes)
                    )
                    locked_until_values.append(locked_until)

                connection.execute(
                    """
                    INSERT INTO login_throttles (
                        scope_type,
                        scope_key,
                        failure_count,
                        first_failed_at,
                        last_failed_at,
                        locked_until
                    ) VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT(scope_type, scope_key) DO UPDATE SET
                        failure_count = excluded.failure_count,
                        first_failed_at = excluded.first_failed_at,
                        last_failed_at = excluded.last_failed_at,
                        locked_until = excluded.locked_until
                    """,
                    (
                        scope_type,
                        scope_key,
                        failure_count,
                        first_failed_at,
                        now_text,
                        locked_until,
                    ),
                )
        return max(locked_until_values, default="")

    def clear_failures(self, flow: str, *, username: str = "", source: str = "") -> None:
        """Limpa os controles de limitação."""
        scopes = list(self._iter_scopes(flow, username, source))
        if not scopes:
            return
        with get_connection(database_path=self.database_path) as connection:
            for scope_type, scope_key, _ in scopes:
                connection.execute(
                    """
                    DELETE FROM login_throttles
                    WHERE scope_type = %s AND scope_key = %s
                    """,
                    (scope_type, scope_key),
                )

    def _cleanup_throttles(self) -> None:
        """Remove controles de limitação expirados."""
        now_text = _as_timestamp()
        stale_before = _as_timestamp(
            _now_utc() - timedelta(minutes=self.login_failure_window_minutes)
        )
        with get_connection(database_path=self.database_path) as connection:
            connection.execute(
                """
                DELETE FROM login_throttles
                WHERE
                    (locked_until != '' AND locked_until <= %s)
                    OR (
                        (locked_until = '' OR locked_until <= %s)
                        AND last_failed_at <= %s
                    )
                """,
                (now_text, now_text, stale_before),
            )

    def locked_until(self, flow: str, username: str, source: str = "") -> str:
        """Obtém o instante de bloqueio."""
        locked_until_values: list[str] = []
        with get_connection(database_path=self.database_path) as connection:
            for scope_type, scope_key, _ in self._iter_scopes(flow, username, source):
                row = connection.execute(
                    """
                    SELECT locked_until
                    FROM login_throttles
                    WHERE scope_type = %s AND scope_key = %s
                    LIMIT 1
                    """,
                    (scope_type, scope_key),
                ).fetchone()
                if row and row["locked_until"]:
                    locked_until_values.append(row["locked_until"])
        valid_values = [
            value for value in locked_until_values if _parse_timestamp(value) > _now_utc()
        ]
        return max(valid_values, default="")

    def _iter_scopes(
        self,
        flow: str,
        username: str,
        source: str,
    ) -> list[tuple[str, str, int]]:
        """Enumera os escopos usados para aplicar limitação e bloqueio."""
        scopes: list[tuple[str, str, int]] = []
        clean_username = username.strip().lower()
        source_hash = self._hash_source(source)
        if clean_username:
            scopes.append((f"{flow}_identity", self._hash_source(clean_username), self.login_failure_limit_username))
        if clean_username and source_hash:
            username_source = self._hash_source(f"{clean_username}|{source_hash}")
            scopes.append(
                (
                    f"{flow}_username_source",
                    username_source,
                    self.login_failure_limit_username,
                )
            )
        if source_hash:
            scopes.append((f"{flow}_source", source_hash, self.login_failure_limit_source))
        return scopes

    def _hash_source(self, source: str) -> str:
        """Calcula o hash da origem."""
        clean_source = source.strip()
        if not clean_source:
            return ""
        return hmac.new(
            self.secret_key.encode("utf-8"),
            clean_source.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:32]

    def _is_login_window_expired(self, first_failed_at: str, now: datetime) -> bool:
        """Verifica se a janela de login expirou."""
        return _parse_timestamp(first_failed_at) <= (
            now - timedelta(minutes=self.login_failure_window_minutes)
        )
