"""Controles transacionais para operações sensíveis do operador."""

from __future__ import annotations

import json
from pathlib import Path

from app.database import get_connection
from app.services import access_policy
from app.services.auth_common import ROLE_ADMIN, _as_timestamp
from app.services.auth_mfa_repository import AuthMfaRepository, MfaState
from app.services.two_factor import without_backup


class SecurityControls:
    def __init__(self, database_path: Path) -> None:
        self.path = database_path

    def reserve_photo(self, actor: int, size: int) -> bool:
        """Debita antes do processamento. Uma linha por operador, renovada a cada dia."""
        if not 0 < size <= 8_000_000:
            return False
        with get_connection(self.path) as db:
            result = db.execute("""
                INSERT INTO photo_usage AS p VALUES (%s, CURRENT_DATE, 1, %s)
                ON CONFLICT (actor) DO UPDATE SET used_on = CURRENT_DATE,
                quantity = CASE WHEN p.used_on = CURRENT_DATE THEN p.quantity + 1 ELSE 1 END,
                total = CASE WHEN p.used_on = CURRENT_DATE THEN p.total + excluded.total ELSE excluded.total END
                WHERE p.used_on <> CURRENT_DATE OR (p.quantity < 100 AND p.total + excluded.total <= 8000000)
                RETURNING actor
            """, (actor, size)).fetchone()
        return result is not None

    def approve(self, operation: str, target: int, actor: int, *, designated: frozenset[int]) -> bool:
        """Confirma a mesma revisão uma vez, ou guarda o primeiro voto por dez minutos."""
        if actor not in designated:
            raise PermissionError
        if operation not in ("patient", "mfa") or (operation == "mfa" and target == actor):
            raise PermissionError
        with get_connection(self.path, write_lock=True) as db:
            revision = self._revision(db, operation, target, actor)
            db.execute("DELETE FROM pending_approvals WHERE expires <= now()")
            consumed = db.execute("""
                DELETE FROM pending_approvals p USING users u
                WHERE p.operation = %s AND p.target = %s AND p.revision = %s AND p.actor <> %s
                  AND p.actor = ANY(%s) AND u.id = p.actor AND u.is_active AND u.role = %s AND p.expires > now()
                RETURNING p.actor, u.username, u.role, u.unit_id
            """, (operation, target, revision, actor, list(designated), ROLE_ADMIN)).fetchone()
            return self._finish_vote(db, consumed, operation, target, actor, revision)

    def _finish_vote(self, db, consumed, operation, target, actor, revision) -> bool:
        if not consumed or not access_policy.allowed(consumed["username"], consumed["role"], consumed["unit_id"]):
            return self._first_vote(db, operation, target, actor, revision)
        if operation == "mfa":
            AuthMfaRepository.revoke_in_transaction(db, target)
        return True

    @staticmethod
    def _revision(db, operation, target, actor):
        admin = db.execute("SELECT username, unit_id FROM users WHERE id = %s AND role = %s AND is_active FOR SHARE",
                           (actor, ROLE_ADMIN)).fetchone()
        if not admin or not access_policy.allowed(admin["username"], ROLE_ADMIN, admin["unit_id"]):
            raise PermissionError
        query = ("SELECT updated_at, xmin::text AS row_version FROM patients WHERE id = %s AND is_active FOR SHARE"
                 if operation == "patient" else
                 "SELECT u.updated_at, m.enrolled_at, m.mfa_enabled FROM users u "
                 "LEFT JOIN user_mfa m ON m.user_id = u.id "
                 "WHERE u.id = %s AND u.is_active FOR SHARE OF u")
        row = db.execute(query, (target,)).fetchone()
        if not row:
            raise PermissionError
        return json.dumps(row, sort_keys=True)

    @staticmethod
    def _first_vote(db, operation, target, actor, revision) -> bool:
        db.execute("""
            INSERT INTO pending_approvals VALUES (%s, %s, %s, %s, now() + interval '10 minutes')
            ON CONFLICT (operation, target) DO UPDATE
            SET actor = excluded.actor, revision = excluded.revision, expires = excluded.expires
            WHERE pending_approvals.revision <> excluded.revision OR pending_approvals.actor <> excluded.actor
        """, (operation, target, actor, revision))
        return False

    def notify(self, user_id: int | None, message: str) -> None:
        with get_connection(self.path) as db:
            db.execute("UPDATE users SET notice = %s, notice_at = now() WHERE id = %s", (message, user_id))

    def notice(self, user_id: int) -> str:
        with get_connection(self.path) as db:
            row = db.execute("SELECT notice, notice_at FROM users WHERE id = %s "
                             "AND notice_at > now() - interval '7 days'", (user_id,)).fetchone()
        return f"{row['notice']} {row['notice_at']:%d/%m/%Y %H:%M %Z}" if row else ""

    def cleanup(self) -> None:
        with get_connection(self.path) as db:
            db.execute("DELETE FROM pending_approvals WHERE expires <= now()")
            db.execute("DELETE FROM photo_usage WHERE used_on < CURRENT_DATE")
            db.execute("DELETE FROM setup_tokens WHERE expires_at <= %s", (_as_timestamp(),))
            db.execute("UPDATE users SET reset_until = NULL WHERE reset_until <= now()")
            db.execute("UPDATE users SET notice = '', notice_at = NULL WHERE notice_at <= now() - interval '7 days'")

    def request_reset(self, target: int, actor: int) -> bool:
        with get_connection(self.path) as db:
            return self._open_recovery(db, target, actor)

    @staticmethod
    def _open_recovery(db, target, actor) -> bool:
        if not access_policy.eligible(db, target):
            return False
        row = db.execute("""
            UPDATE users SET reset_until = now() + interval '15 minutes',
                notice = 'Recuperação de senha solicitada.', notice_at = now()
            WHERE id = %s AND is_active AND id <> %s
                AND EXISTS (SELECT 1 FROM users a WHERE a.id = %s AND a.is_active AND a.role = %s)
                AND EXISTS (SELECT 1 FROM user_mfa m WHERE m.user_id = users.id AND m.mfa_enabled)
            RETURNING id
        """, (target, actor, actor, ROLE_ADMIN)).fetchone()
        return row is not None

    def recovery_open(self, target: int) -> bool:
        with get_connection(self.path) as db:
            row = db.execute("SELECT id FROM users WHERE id = %s AND is_active AND reset_until > now()",
                             (target,)).fetchone()
        return bool(row)

    def recover(self, state: MfaState, step: int, matched: str, password_hash: str) -> None:
        """Revalida janela, cadastro e códigos. Qualquer conflito desfaz a transação inteira."""
        with get_connection(self.path) as db:
            self._recover_in_transaction(db, state, step, matched, password_hash)

    def _recover_in_transaction(self, db, state, step, matched, password_hash) -> None:
        if not access_policy.eligible(db, state.user_id):
            raise ValueError("A autorização mudou durante a recuperação.")
        changed = db.execute("""
            UPDATE users SET password_hash = %s, updated_at = %s, reset_until = NULL,
                notice = 'Senha recuperada. Sessões encerradas.', notice_at = now()
            WHERE id = %s AND is_active AND reset_until > clock_timestamp() RETURNING id
        """, (password_hash, _as_timestamp(), state.user_id)).fetchone()
        self._consume_factors(db, changed, state, step, matched)
        db.execute("DELETE FROM sessions WHERE user_id = %s", (state.user_id,))

    @staticmethod
    def _consume_factors(db, changed, state, step, matched) -> None:
        if not changed:
            raise ValueError
        remaining = json.dumps(without_backup(state.backup_code_hashes, matched))
        row = db.execute("""
            UPDATE user_mfa SET last_totp_step = %s, backup_codes_json = %s
            WHERE user_id = %s AND mfa_enabled AND enrolled_at = %s AND last_totp_step < %s
              AND backup_codes_json::jsonb = %s::jsonb RETURNING user_id
        """, (step, remaining, state.user_id, state.enrolled_at, step, json.dumps(state.backup_code_hashes))).fetchone()
        if not row:
            raise ValueError
