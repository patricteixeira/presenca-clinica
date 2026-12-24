from __future__ import annotations

import os
from pathlib import Path

from app.database import drop_database_schema


def require_postgres_url() -> None:
    if not os.getenv("APP_TEST_DATABASE_URL", "").strip():
        raise RuntimeError("APP_TEST_DATABASE_URL deve apontar para um PostgreSQL de teste.")


def drop_test_schema(database_path: Path) -> None:
    if os.getenv("APP_TEST_DATABASE_URL", "").strip():
        drop_database_schema(database_path)
