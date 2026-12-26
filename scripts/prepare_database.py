"""Prepara uma base dedicada com a conta proprietária antes de iniciar o servidor."""

import os
from pathlib import Path

from app.config import APP_ENV
from app.database import get_connection, validate_production_dsn
from app.services.attendance_service import AttendanceService
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService


def main() -> None:
    if APP_ENV == "production":
        validate_production_dsn(os.environ["PRESENCA_DATABASE_URL"])
    audit = AuditService(initialize_runtime=True)
    audit.require_runtime_secret_compatible()
    if not audit.verify_chain():
        raise RuntimeError("Trilha inconsistente. Revise a base antes de migrar.")
    auth = AuthService(initialize_runtime=True)
    if not auth.has_users():
        raise RuntimeError("Forneça as credenciais iniciais para a preparação.")
    AttendanceService(initialize_runtime=True)
    grants = Path(__file__).with_name("grant_runtime.sql").read_text(encoding="utf-8")
    with get_connection() as connection:
        connection.execute(grants)


if __name__ == "__main__":
    main()
