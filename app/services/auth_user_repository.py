"""Persistência e mapeamento dos usuários do sistema."""

from __future__ import annotations

from pathlib import Path

from app.config import DATABASE_PATH
from app.database import DatabaseIntegrityError, get_connection
from app.models import Session, User
from app.services.auth_common import ROLE_ADMIN, _as_timestamp


class AuthUserRepository:
    """Cuida da persistência e recuperação das contas de usuário."""

    def __init__(
        self,
        database_path: Path = DATABASE_PATH,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.database_path = database_path

    def has_users(self) -> bool:
        """Informa se já existe ao menos um usuário cadastrado no sistema."""
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute("SELECT 1 FROM users LIMIT 1").fetchone()
        return row is not None

    def create_initial_admin(self, *, username: str, password_hash: str) -> User:
        """Cria o administrador inicial sob lock global (A-07).

        Antes a checagem `has_users()` e o INSERT estavam em transações separadas; sob
        concorrência, dois POST /setup simultâneos podiam criar dois admins. Aqui
        serializamos com `write_lock=True` (mesmo lock usado por `_consume_token`) e
        revalidamos a invariante dentro da tx.
        """
        now = _as_timestamp()
        with get_connection(database_path=self.database_path, write_lock=True) as connection:
            row = connection.execute("SELECT 1 FROM users LIMIT 1").fetchone()
            if row is not None:
                raise ValueError("A configuração inicial já foi concluída.")
            cursor = connection.execute(
                """
                INSERT INTO users (
                    username,
                    password_hash,
                    role,
                    is_active,
                    created_at,
                    updated_at
                ) VALUES (%s, %s, 'admin', TRUE, %s, %s)
                RETURNING id
                """,
                (
                    username,
                    password_hash,
                    now,
                    now,
                ),
            )
            inserted = cursor.fetchone()
            user_id = int(inserted["id"])

        user = self.get_user(user_id)
        if user is None:
            raise RuntimeError("Não foi possível recuperar o usuário criado.")
        return user

    def list_users(self, *, limit: int = 100, offset: int = 0) -> list[User]:
        """Lista os usuários."""
        safe_limit = max(1, min(limit, 100))
        safe_offset = max(0, offset)
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT id, username, role, is_active, created_at, updated_at, unit_id
                FROM users
                ORDER BY LOWER(username), username
                LIMIT %s OFFSET %s
                """,
                (safe_limit, safe_offset),
            ).fetchall()
        return [self.row_to_user(row) for row in rows]

    def count_users(self) -> int:
        """Conta os usuários cadastrados."""
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute("SELECT COUNT(*) AS total FROM users").fetchone()
        return int(row["total"]) if row else 0

    def create_user(
        self,
        *,
        username: str,
        password_hash: str,
        role: str,
        is_active: bool,
        unit_id: int | None = None,
    ) -> User:
        """Cria um usuário."""
        now = _as_timestamp()
        try:
            with get_connection(database_path=self.database_path) as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO users (
                        username,
                        password_hash,
                        role,
                        is_active,
                        unit_id,
                        created_at,
                        updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        username,
                        password_hash,
                        role,
                        is_active,
                        unit_id,
                        now,
                        now,
                    ),
                )
                inserted = cursor.fetchone()
                user_id = int(inserted["id"])
        except DatabaseIntegrityError as error:
            raise ValueError("Já existe um usuário com esse identificador.") from error

        user = self.get_user(user_id)
        if user is None:
            raise RuntimeError("Não foi possível recuperar o usuário criado.")
        return user

    def update_user(
        self,
        user_id: int,
        *,
        role: str,
        is_active: bool,
        unit_id: int | None = None,
        clear_unit: bool = False,
    ) -> User:
        """Atualiza um usuário garantindo a invariante 'sempre há admin ativo' (A-06).

        Antes existia uma janela: o serviço chamava count_active_admins() em uma tx separada,
        depois o repositório fazia o UPDATE em outra. Dois admins concorrentes rebaixando-se
        viam contagem 2 e ambos passavam, zerando a base. A correção: serializar tudo na
        mesma tx com FOR UPDATE sobre os admins ativos, então recontar antes do UPDATE.

        A-08: `unit_id` atualiza a unidade; `clear_unit=True` a define como NULL.
        Se nem `unit_id` nem `clear_unit` forem fornecidos, a unidade não é alterada.
        """
        unit_clause = ""
        parameters: list[object] = [
            role,
            is_active,
            _as_timestamp(),
        ]
        if unit_id is not None:
            unit_clause = ", unit_id = %s"
            parameters.append(unit_id)
        elif clear_unit:
            unit_clause = ", unit_id = NULL"
        parameters.append(user_id)

        with get_connection(database_path=self.database_path) as connection:
            # Locka todas as linhas de admins ativos — qualquer update concorrente espera.
            connection.execute(
                "SELECT id FROM users WHERE role = %s AND is_active = TRUE FOR UPDATE",
                (ROLE_ADMIN,),
            )
            current = connection.execute(
                "SELECT role, is_active FROM users WHERE id = %s FOR UPDATE",
                (user_id,),
            ).fetchone()
            if current is None:
                raise ValueError("Usuário não encontrado.")
            still_admin_after_update = role == ROLE_ADMIN and is_active
            was_active_admin = current["role"] == ROLE_ADMIN and bool(current["is_active"])
            if was_active_admin and not still_admin_after_update:
                remaining = connection.execute(
                    "SELECT COUNT(*) AS total FROM users WHERE role = %s AND is_active = TRUE",
                    (ROLE_ADMIN,),
                ).fetchone()
                if int(remaining["total"]) <= 1:
                    raise ValueError(
                        "O último administrador ativo não pode ser desativado ou perder o papel de admin."
                    )
            connection.execute(
                f"""
                UPDATE users
                SET role = %s, is_active = %s, updated_at = %s{unit_clause},
                    reset_until = NULL, notice = 'Permissões da conta atualizadas.', notice_at = now(),
                    access_reference = CASE WHEN is_active THEN access_reference ELSE CURRENT_TIMESTAMP END
                WHERE id = %s
                """,
                tuple(parameters),
            )
            connection.execute("DELETE FROM pending_approvals WHERE actor = %s OR (operation = 'mfa' AND target = %s)",
                               (user_id, user_id))
            connection.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))

        user = self.get_user(user_id)
        if user is None:
            raise RuntimeError("Não foi possível recuperar o usuário atualizado.")
        return user

    def replace_own_password(self, session: Session, password_hash: str) -> None:
        """Valida o vínculo da sessão e encerra o acesso na mesma transação da troca."""
        with get_connection(database_path=self.database_path) as connection:
            connection.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (session.user_id,))
            changed = connection.execute(
                """
                UPDATE users SET password_hash = %s, updated_at = %s, reset_until = NULL,
                    notice = 'Senha da conta alterada.', notice_at = now()
                WHERE id = %s AND is_active AND EXISTS (
                    SELECT 1 FROM sessions WHERE id = %s AND user_id = users.id
                      AND token_digest = %s AND auth_stage = 'active' AND expires_at > %s
                ) RETURNING id
                """,
                (password_hash, _as_timestamp(), session.user_id, session.id, session.token_digest, _as_timestamp()),
            ).fetchone()
            self._finish_password_change(connection, changed)

    @staticmethod
    def _finish_password_change(connection, changed) -> None:
        if not changed:
            raise PermissionError("Sessão encerrada.")
        connection.execute("DELETE FROM sessions WHERE user_id = %s", (changed["id"],))

    def count_active_admins(self) -> int:
        """Conta quantos administradores ativos permanecem no sistema."""
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS total
                FROM users
                WHERE role = %s AND is_active = TRUE
                """,
                (ROLE_ADMIN,),
            ).fetchone()
        return int(row["total"]) if row else 0

    def get_user(self, user_id: int | None) -> User | None:
        """Obtém um usuário."""
        if user_id is None:
            return None
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                "SELECT id, username, role, is_active, created_at, updated_at, unit_id FROM users WHERE id = %s LIMIT 1",
                (user_id,),
            ).fetchone()
        return self.row_to_user(row) if row else None

    def get_user_by_username(self, username: str) -> User | None:
        """Obtém o usuário pelo nome de usuário."""
        clean_username = username.strip().lower()
        if not clean_username:
            return None
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                "SELECT id, username, role, is_active, created_at, updated_at, unit_id FROM users WHERE username = %s LIMIT 1",
                (clean_username,),
            ).fetchone()
        return self.row_to_user(row) if row else None

    def get_active_user_with_password(self, username: str, *, require_unit: bool = False) -> tuple[User, str] | None:
        """Obtém um usuário ativo com o respectivo hash de senha."""
        clean_username = username.strip().lower()
        if not clean_username:
            return None
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                """
                SELECT u.id, u.username, u.role, u.is_active, u.created_at, u.updated_at, u.unit_id, u.password_hash
                FROM users u LEFT JOIN units t ON t.id = u.unit_id
                WHERE u.username = %s AND u.is_active
                  AND (u.role = %s OR t.is_active OR (u.unit_id IS NULL AND NOT %s))
                  AND u.access_reference > CURRENT_TIMESTAMP - INTERVAL '45 days'
                LIMIT 1
                """,
                (clean_username, ROLE_ADMIN, require_unit),
            ).fetchone()
        if row is None:
            return None
        return self.row_to_user(row), row["password_hash"]

    def get_password_hash(self, user_id: int) -> str | None:
        """Obtém o hash da senha."""
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                "SELECT password_hash FROM users WHERE id = %s LIMIT 1",
                (user_id,),
            ).fetchone()
        return row["password_hash"] if row else None

    def row_to_user(self, row, *, prefix: str = "") -> User:
        """Converte uma linha do banco em usuário."""
        def field(name: str):
            return row[f"{prefix}{name}"]

        keys = row.keys() if hasattr(row, "keys") else row._fields if hasattr(row, "_fields") else []
        unit_key = f"{prefix}unit_id"
        unit_id = int(field("unit_id")) if unit_key in keys and field("unit_id") is not None else None

        return User(
            id=field("id"),
            username=field("username"),
            role=field("role"),
            is_active=bool(field("is_active")),
            created_at=field("created_at"),
            updated_at=field("updated_at"),
            unit_id=unit_id,
        )
