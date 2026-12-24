"""Persistência do segundo fator (TOTP) por usuário.

O segredo TOTP é sensível e é cifrado em repouso pelo :class:`DataProtector`
(mesmo padrão usado para PII de pacientes). Os códigos de backup nunca são
guardados em texto: armazenamos apenas o hash salgado PBKDF2-SHA256 (ver
``two_factor``; hashes SHA-256 legados seguem verificáveis), em uma lista JSON
de uso único — cada código consumido é removido da lista.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.config import DATABASE_PATH
from app.database import get_connection
from app.services.auth_common import _as_timestamp
from app.services.data_protection import DataProtector

_MFA_SECRET_PURPOSE = "mfa-totp-secret"


@dataclass(slots=True)
class MfaState:
    """Estado de MFA de um usuário, já com o segredo TOTP em texto claro."""

    user_id: int
    secret: str
    mfa_enabled: bool
    enrolled_at: str
    backup_code_hashes: tuple[str, ...]


class AuthMfaRepository:
    """Lê e grava o estado de MFA, cifrando o segredo TOTP em repouso."""

    def __init__(
        self,
        database_path: Path = DATABASE_PATH,
        *,
        data_protector: DataProtector,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.database_path = database_path
        self.data_protector = data_protector

    def get_state(self, user_id: int | None) -> MfaState | None:
        """Obtém o estado de MFA do usuário, descriptografando o segredo TOTP."""
        if user_id is None:
            return None
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM user_mfa WHERE user_id = %s LIMIT 1",
                (user_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_state(row)

    def is_enrolled(self, user_id: int | None) -> bool:
        """Informa se o usuário já concluiu o cadastro do segundo fator."""
        state = self.get_state(user_id)
        return bool(state and state.mfa_enabled)

    def upsert_enrollment(
        self,
        user_id: int,
        *,
        secret: str,
        backup_code_hashes: tuple[str, ...],
    ) -> MfaState | None:
        """Insere o primeiro cadastro; conflito de usuário preserva o estado e retorna None."""
        secret_ciphertext = self._encrypt_secret(secret)
        now = _as_timestamp()
        codes_json = json.dumps(list(backup_code_hashes))
        with get_connection(database_path=self.database_path) as connection:
            inserted = connection.execute(
                """
                INSERT INTO user_mfa (
                    user_id, secret_ciphertext, mfa_enabled, enrolled_at, backup_codes_json
                ) VALUES (%s, %s, TRUE, %s, %s)
                ON CONFLICT(user_id) DO NOTHING
                RETURNING user_id
                """,
                (user_id, secret_ciphertext, now, codes_json),
            ).fetchone()
        if inserted is None:
            return None
        state = self.get_state(user_id)
        if state is None:
            raise RuntimeError("Não foi possível recuperar o estado de MFA criado.")
        return state

    def consume_backup_code_hash(self, user_id: int, code_hash: str) -> bool:
        """Consome (remove) um hash de backup de uso único; retorna se havia correspondência."""
        with get_connection(database_path=self.database_path, write_lock=True) as connection:
            row = connection.execute(
                "SELECT backup_codes_json FROM user_mfa WHERE user_id = %s LIMIT 1",
                (user_id,),
            ).fetchone()
            if row is None:
                return False
            hashes = self._decode_hashes(row["backup_codes_json"])
            if code_hash not in hashes:
                return False
            remaining = [value for value in hashes if value != code_hash]
            connection.execute(
                "UPDATE user_mfa SET backup_codes_json = %s WHERE user_id = %s",
                (json.dumps(remaining), user_id),
            )
        return True

    def clear_enrollment(self, user_id: int | None) -> bool:
        """Remove o cadastro de MFA do usuário (reset administrativo).

        Retorna ``True`` se havia um registro removido; ``False`` se já não havia MFA
        (idempotente). Roda sob ``write_lock`` para serializar com outras escritas.
        """
        if user_id is None:
            return False
        with get_connection(database_path=self.database_path, write_lock=True) as connection:
            cursor = connection.execute(
                "DELETE FROM user_mfa WHERE user_id = %s",
                (user_id,),
            )
            return bool(cursor.rowcount)

    def _encrypt_secret(self, secret: str) -> str:
        """Cifra o segredo TOTP em repouso (texto claro quando a cifra está desabilitada)."""
        encrypted = self.data_protector.encrypt_text(secret, purpose=_MFA_SECRET_PURPOSE)
        return encrypted or ""

    def _decrypt_secret(self, ciphertext: str) -> str:
        """Descriptografa o segredo TOTP armazenado."""
        if not ciphertext:
            return ""
        decrypted = self.data_protector.decrypt_text(ciphertext, purpose=_MFA_SECRET_PURPOSE)
        return decrypted or ""

    def _decode_hashes(self, raw: str) -> list[str]:
        """Decodifica a lista JSON de hashes de backup, tolerando dados malformados."""
        try:
            value = json.loads(raw or "[]")
        except (ValueError, TypeError):
            return []
        if not isinstance(value, list):
            return []
        return [str(item) for item in value]

    def _row_to_state(self, row) -> MfaState:
        """Converte uma linha do banco em :class:`MfaState`."""
        return MfaState(
            user_id=int(row["user_id"]),
            secret=self._decrypt_secret(row["secret_ciphertext"]),
            mfa_enabled=bool(row["mfa_enabled"]),
            enrolled_at=row["enrolled_at"] or "",
            backup_code_hashes=tuple(self._decode_hashes(row["backup_codes_json"])),
        )
