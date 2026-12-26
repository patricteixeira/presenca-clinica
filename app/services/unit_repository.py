"""Persistência e mapeamento das unidades de atendimento (A-08)."""

from __future__ import annotations

from pathlib import Path

from app.config import DATABASE_PATH
from app.database import DatabaseIntegrityError, get_connection
from app.models import Unit
from app.services.auth_common import ROLE_ADMIN, _as_timestamp


class UnitRepository:
    """Cuida da persistência e recuperação das unidades de atendimento."""

    def __init__(self, database_path: Path = DATABASE_PATH) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.database_path = database_path

    def list_units(self, *, active_only: bool = False) -> list[Unit]:
        """Lista as unidades cadastradas."""
        query = "SELECT * FROM units"
        if active_only:
            query += " WHERE is_active = TRUE"
        query += " ORDER BY LOWER(name), name"
        with get_connection(database_path=self.database_path) as connection:
            rows = connection.execute(query).fetchall()
        return [self._row_to_unit(row) for row in rows]

    def get_unit(self, unit_id: int) -> Unit | None:
        """Obtém uma unidade pelo identificador."""
        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM units WHERE id = %s LIMIT 1",
                (unit_id,),
            ).fetchone()
        return self._row_to_unit(row) if row else None

    def create_unit(self, *, name: str) -> Unit:
        """Cria uma unidade de atendimento."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("O nome da unidade não pode estar em branco.")
        now = _as_timestamp()
        try:
            with get_connection(database_path=self.database_path) as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO units (name, is_active, created_at)
                    VALUES (%s, TRUE, %s)
                    RETURNING id
                    """,
                    (clean_name, now),
                )
                inserted = cursor.fetchone()
                unit_id = int(inserted["id"])
        except DatabaseIntegrityError as error:
            raise ValueError("Já existe uma unidade com esse nome.") from error

        unit = self.get_unit(unit_id)
        if unit is None:
            raise RuntimeError("Não foi possível recuperar a unidade criada.")
        return unit

    def update_unit(self, unit_id: int, *, name: str, is_active: bool) -> Unit:
        """Atualiza os dados de uma unidade."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("O nome da unidade não pode estar em branco.")
        try:
            self._apply_unit_status(unit_id, clean_name, is_active)
        except DatabaseIntegrityError as error:
            raise ValueError("Já existe uma unidade com esse nome.") from error

        unit = self.get_unit(unit_id)
        if unit is None:
            raise RuntimeError("Unidade não encontrada após atualização.")
        return unit

    def _apply_unit_status(self, unit_id, name, is_active) -> None:
        with get_connection(database_path=self.database_path) as connection:
            connection.execute("UPDATE units SET name = %s, is_active = %s WHERE id = %s", (name, is_active, unit_id))
            self._revoke_inactive_unit(connection, unit_id, is_active)

    @staticmethod
    def _revoke_inactive_unit(connection, unit_id, is_active) -> None:
        if is_active:
            return
        params = (unit_id, ROLE_ADMIN)
        connection.execute("UPDATE users SET reset_until = NULL WHERE unit_id = %s AND role <> %s", params)
        connection.execute("DELETE FROM sessions s USING users u WHERE s.user_id = u.id "
                           "AND u.unit_id = %s AND u.role <> %s", params)

    def _row_to_unit(self, row) -> Unit:
        """Converte uma linha do banco em unidade."""
        return Unit(
            id=row["id"],
            name=row["name"],
            is_active=bool(row["is_active"]),
            created_at=row["created_at"],
        )
