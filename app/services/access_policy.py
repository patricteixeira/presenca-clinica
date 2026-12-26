"""Concessões externas. A autorização final continua limitada à conta e à unidade locais."""

from datetime import UTC, date, datetime
import os
from pathlib import Path
import re

from app.config import APP_ENV
from app.services.auth_common import ROLE_ADMIN, ROLE_OPTIONS
from app.services.restricted_json import read_restricted


def read_grants() -> dict:
    grants = read_restricted(Path(os.getenv("APP_ACCESS_POLICY_FILE", "")), 1048576)
    if not isinstance(grants, dict) or not all(re.fullmatch("[a-z0-9._-]{4,64}", k) for k in grants):
        raise ValueError("Inventário de contas inválido.")
    return grants


def require_inventory() -> None:
    try:
        grants = read_grants()
    except (ValueError, OSError, RecursionError):
        raise RuntimeError("APP_ACCESS_POLICY_FILE ausente ou inválido.") from None
    if not any(_active_admin(name, entry) for name, entry in grants.items()):
        raise RuntimeError("APP_ACCESS_POLICY_FILE sem concessão administrativa vigente.")


def _active_admin(name: str, entry) -> bool:
    return isinstance(entry, dict) and authorized(entry, name, ROLE_ADMIN, entry.get("unit_id"))


def _period(entry: dict) -> bool:
    today = datetime.now(UTC).date()
    try:
        start, stop, reviewed = (date.fromisoformat(entry[k]) for k in ("start", "stop", "reviewed"))
    except (ValueError, TypeError, KeyError):
        return False
    if (start.isoformat(), stop.isoformat(), reviewed.isoformat()) != (entry["start"], entry["stop"], entry["reviewed"]):
        return False
    return start <= today < stop and 0 <= (today - reviewed).days < 90


def _identity(entry: dict, username: str) -> bool:
    keys = ("name", "department", "approved_by", "ticket")
    if set(entry) != {*keys, "start", "stop", "reviewed", "role", "unit_id"}:
        return False
    if not all(isinstance(entry.get(k), str) and 0 < len(entry[k].strip()) <= 120 for k in keys):
        return False
    return entry["approved_by"].strip().casefold() != username.casefold()


def authorized(entry, username: str, role: str, unit_id: int | None) -> bool:
    if not isinstance(entry, dict) or role not in ROLE_OPTIONS or role != entry.get("role"):
        return False
    if "unit_id" not in entry or unit_id != entry["unit_id"]:
        return False
    assigned = type(entry["unit_id"]) is int and 0 < entry["unit_id"] <= 2147483647
    if not assigned and not (role == ROLE_ADMIN and entry["unit_id"] is None):
        return False
    return _period(entry) and _identity(entry, username)


def allowed(username: str, role: str, unit_id: int | None) -> bool:
    """Relê a versão publicada para que a revogação alcance sessões existentes."""
    if APP_ENV != "production" and not os.getenv("APP_ACCESS_POLICY_FILE"):
        return True
    try:
        return authorized(read_grants().get(username), username, role, unit_id)
    except (ValueError, OSError, RecursionError):
        return False


def require_grant(username: str, role: str, unit_id: int | None) -> None:
    if not allowed(username, role, unit_id):
        raise ValueError("A conta precisa de uma autorização vigente para este papel e unidade.")


def eligible(db, user_id: int) -> bool:
    row = db.execute("""
        SELECT username, role, unit_id FROM users u WHERE id = %s AND is_active
        AND (u.role = %s OR (u.unit_id IS NULL AND NOT %s)
             OR EXISTS (SELECT 1 FROM units t WHERE t.id = u.unit_id AND t.is_active))
        FOR UPDATE
    """, (user_id, ROLE_ADMIN, APP_ENV == "production")).fetchone()
    return bool(row and allowed(row["username"], row["role"], row["unit_id"]))
