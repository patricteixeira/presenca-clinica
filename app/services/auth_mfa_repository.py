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
from app.services import access_policy
from app.services.two_factor import without_backup
from app.services.auth_common import _as_timestamp
from app.services.data_protection import DataProtector

_MFA_SECRET_PURPOSE = "mfa-totp-secret"


@dataclass(slots=True, repr=False)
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

    def database_time(self) -> float:
        with get_connection(self.database_path) as db:
            row = db.execute("SELECT EXTRACT(EPOCH FROM clock_timestamp()) AS instant").fetchone()
        return float(row["instant"])

    def totp_state(self, user_id: int) -> MfaState | None:
        with get_connection(self.database_path) as db:
            row = db.execute("SELECT secret_ciphertext, enrolled_at FROM user_mfa "
                             "WHERE mfa_enabled AND user_id = %s", (user_id,)).fetchone()
        if not row:
            return None
        return MfaState(user_id, self._decrypt_secret(row["secret_ciphertext"]), True, row["enrolled_at"], ())

    def backup_hashes(self, user_id: int) -> tuple[str, ...]:
        with get_connection(self.database_path) as db:
            row = db.execute("SELECT backup_codes_json FROM user_mfa WHERE mfa_enabled AND user_id = %s",
                             (user_id,)).fetchone()
        return tuple(self._decode_hashes(row["backup_codes_json"])) if row else ()

    def recovery_state(self, username: str) -> MfaState | None:
        """Apenas uma autorização vigente libera os dois fatores para a recuperação."""
        with get_connection(self.database_path) as db:
            row = db.execute("""
                SELECT m.user_id, m.mfa_enabled, m.secret_ciphertext, m.enrolled_at, m.backup_codes_json, u.role, u.unit_id
                FROM users u JOIN user_mfa m ON u.id = m.user_id
                WHERE u.username = %s AND u.is_active AND m.mfa_enabled AND u.reset_until > clock_timestamp()
            """, (username,)).fetchone()
        if not row or not access_policy.allowed(username, row["role"], row["unit_id"]):
            return None
        return self._row_to_state(row)

    def is_enrolled(self, user_id: int | None) -> bool:
        """Informa se o usuário já concluiu o cadastro do segundo fator."""
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute("SELECT mfa_enabled FROM user_mfa WHERE user_id = %s", (user_id,)).fetchone()
        return bool(row and row["mfa_enabled"])

    def upsert_enrollment(
        self,
        user_id: int,
        *,
        secret: str,
        backup_code_hashes: tuple[str, ...],
        last_totp_step: int = -1,
    ) -> MfaState | None:
        """Insere o primeiro cadastro; conflito de usuário preserva o estado e retorna None."""
        secret_ciphertext = self._encrypt_secret(secret)
        now = _as_timestamp()
        codes_json = json.dumps(list(backup_code_hashes))
        with get_connection(database_path=self.database_path) as connection:
            inserted = connection.execute(
                """
                INSERT INTO user_mfa (
                    user_id, secret_ciphertext, mfa_enabled, enrolled_at, backup_codes_json, last_totp_step
                ) VALUES (%s, %s, TRUE, %s, %s, %s)
                ON CONFLICT(user_id) DO NOTHING
                RETURNING user_id
                """,
                (user_id, secret_ciphertext, now, codes_json, last_totp_step),
            ).fetchone()
            self._notify_enrollment(connection, inserted)
        if inserted is None:
            return None
        state = self.get_state(user_id)
        if state is None:
            raise RuntimeError("Não foi possível recuperar o estado de MFA criado.")
        return state

    @staticmethod
    def _notify_enrollment(connection, inserted) -> None:
        if inserted:
            connection.execute("UPDATE users SET notice = 'Segundo fator cadastrado.', notice_at = now() "
                               "WHERE id = %s", (inserted["user_id"],))

    def consume_totp_step(self, state: MfaState, step: int) -> bool:
        """Apenas a primeira confirmação pode avançar o contador deste cadastro."""
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                """
                UPDATE user_mfa SET last_totp_step = %s
                WHERE user_id = %s AND mfa_enabled AND enrolled_at = %s AND last_totp_step < %s
                RETURNING user_id
                """,
                (step, state.user_id, state.enrolled_at, step),
            ).fetchone()
        return row is not None

    def consume_backup_code_hash(self, user_id: int, code_hash: str) -> bool:
        """Consome (remove) um hash de backup de uso único; retorna se havia correspondência."""
        with get_connection(database_path=self.database_path, write_lock=True) as connection:
            row = connection.execute(
                "SELECT backup_codes_json FROM user_mfa WHERE user_id = %s AND mfa_enabled FOR UPDATE",
                (user_id,),
            ).fetchone()
            if row is None:
                return False
            hashes = self._decode_hashes(row["backup_codes_json"])
            remaining = self._remaining_hashes(hashes, code_hash)
            if remaining is None:
                return False
            connection.execute(
                "UPDATE user_mfa SET backup_codes_json = %s WHERE user_id = %s",
                (json.dumps(remaining), user_id),
            )
        return True

    @staticmethod
    def _remaining_hashes(hashes, code_hash):
        try:
            return without_backup(hashes, code_hash)
        except ValueError:
            return None

    def clear_enrollment(self, user_id: int | None) -> bool:
        """Remove o cadastro de MFA do usuário (reset administrativo).

        Retorna ``True`` se havia um registro removido; ``False`` se já não havia MFA
        (idempotente). Roda sob ``write_lock`` para serializar com outras escritas.
        """
        if user_id is None:
            return False
        with get_connection(database_path=self.database_path, write_lock=True) as connection:
            return self.revoke_in_transaction(connection, user_id)

    @staticmethod
    def revoke_in_transaction(connection, user_id: int) -> bool:
        connection.execute("UPDATE users SET reset_until = NULL, notice = 'Segundo fator revogado.', "
                           "notice_at = now() WHERE id = %s", (user_id,))
        cursor = connection.execute("DELETE FROM user_mfa WHERE user_id = %s", (user_id,))
        connection.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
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
