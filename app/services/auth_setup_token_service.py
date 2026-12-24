"""Fluxo dedicado aos desafios curtos de bootstrap local."""

from __future__ import annotations

import hmac
import secrets
from datetime import timedelta
from pathlib import Path

from app.config import DATABASE_PATH
from app.database import get_connection
from app.services.auth_common import _as_timestamp, _now_utc, _parse_timestamp
from app.services.auth_security import AuthSecurityService


class AuthSetupTokenService:
    """Gera, persiste e consome tokens curtos de configuração inicial."""

    def __init__(
        self,
        database_path: Path = DATABASE_PATH,
        *,
        security: AuthSecurityService,
        ttl_seconds: int,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.database_path = database_path
        self.security = security
        self.ttl_seconds = max(1, int(ttl_seconds))

    def create_token(self, *, source: str) -> str:
        """Cria um token curto, assinado e consumível uma única vez."""
        clean_source = source.strip() or "local"
        self._cleanup_expired_tokens()
        token_id = secrets.token_urlsafe(24)
        expires_at = _as_timestamp(_now_utc() + timedelta(seconds=self.ttl_seconds))
        source_hash = self._hash_source(clean_source)
        signature = self.security.sign_value(
            f"setup|{token_id}|{source_hash}|{expires_at}"
        )
        self._store_token(
            token_id=token_id,
            source_hash=source_hash,
            expires_at=expires_at,
        )
        return ".".join((token_id, expires_at, signature))

    def validate_token(self, *, source: str, token: str) -> bool:
        """Valida assinatura, expiração e consumo único do token informado."""
        clean_source = source.strip() or "local"
        token_parts = (token or "").split(".", 2)
        if len(token_parts) != 3:
            return False
        token_id, expires_at, signature = token_parts
        if not token_id or not expires_at or not signature:
            return False
        source_hash = self._hash_source(clean_source)
        expected_signature = self.security.sign_value(
            f"setup|{token_id}|{source_hash}|{expires_at}"
        )
        if not hmac.compare_digest(expected_signature, signature):
            return False
        try:
            expires_at_dt = _parse_timestamp(expires_at)
        except ValueError:
            return False
        if expires_at_dt <= _now_utc():
            self._cleanup_expired_tokens()
            return False
        return self._consume_token(
            token_id=token_id,
            source_hash=source_hash,
            expires_at=expires_at,
        )

    def _hash_source(self, source: str) -> str:
        """Calcula o hash estável da origem que pediu o bootstrap."""
        clean_source = source.strip()
        if not clean_source:
            return ""
        return self.security.sign_value(f"setup-source|{clean_source}")[:32]

    def _store_token(
        self,
        *,
        token_id: str,
        source_hash: str,
        expires_at: str,
    ) -> None:
        """Persiste o desafio pendente da origem local.

        A-07: roda sob `write_lock=True` para serializar DELETE+INSERT — assim ninguém
        consegue ver dois tokens válidos da mesma origem ao mesmo tempo. A UNIQUE em
        setup_tokens(source_hash) é o último cinto de segurança no banco.
        """
        with get_connection(database_path=self.database_path, write_lock=True) as connection:
            connection.execute(
                "DELETE FROM setup_tokens WHERE source_hash = %s",
                (source_hash,),
            )
            connection.execute(
                """
                INSERT INTO setup_tokens (token_id, source_hash, expires_at, created_at)
                VALUES (%s, %s, %s, %s)
                """,
                (
                    token_id,
                    source_hash,
                    expires_at,
                    _as_timestamp(),
                ),
            )

    def _consume_token(
        self,
        *,
        token_id: str,
        source_hash: str,
        expires_at: str,
    ) -> bool:
        """Consome o desafio pendente apenas quando ele ainda está íntegro e válido."""
        with get_connection(database_path=self.database_path, write_lock=True) as connection:
            row = connection.execute(
                """
                SELECT expires_at
                FROM setup_tokens
                WHERE token_id = %s AND source_hash = %s
                LIMIT 1
                """,
                (token_id, source_hash),
            ).fetchone()
            if row is None:
                return False
            stored_expires_at = row["expires_at"] or ""
            if stored_expires_at != expires_at:
                return False
            if _parse_timestamp(stored_expires_at) <= _now_utc():
                connection.execute(
                    "DELETE FROM setup_tokens WHERE token_id = %s",
                    (token_id,),
                )
                return False
            cursor = connection.execute(
                """
                DELETE FROM setup_tokens
                WHERE token_id = %s AND source_hash = %s AND expires_at = %s
                """,
                (token_id, source_hash, stored_expires_at),
            )
        return cursor.rowcount == 1

    def _cleanup_expired_tokens(self) -> None:
        """Remove desafios expirados do armazenamento local."""
        with get_connection(database_path=self.database_path) as connection:
            connection.execute(
                "DELETE FROM setup_tokens WHERE expires_at <= %s",
                (_as_timestamp(),),
            )
