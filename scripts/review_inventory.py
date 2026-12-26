"""Confere cadastros restritos e versões instaladas. A saída não enumera usuários nem endereços."""

import argparse
from datetime import UTC, date, datetime
import json
from pathlib import Path

from app.services.restricted_json import read_restricted
from app.services.software_inventory import inventory

ROOT = Path(__file__).resolve().parents[1]


def _has(row, *fields):
    return all(isinstance(row.get(k), str) and 0 < len(row[k].strip()) <= 180 for k in fields)


def _recent(row, today, days):
    return row.get("authorized") is True and 0 <= (today - date.fromisoformat(row["reviewed"])).days < days


def _supported(row, today):
    if date.fromisoformat(row["installed"]) > today:
        return False
    if date.fromisoformat(row["supported_until"]) >= today:
        return True
    if not _has(row, "exception", "mitigation", "accepted_by", "exception_until"):
        return False
    return date.fromisoformat(row["exception_until"]) > today


def _valid(row, kind, today):
    if kind == "assets":
        return _has(row, "id", "hostname", "owner", "department", "address", "hardware") and _recent(row, today, 180)
    if kind == "services":
        return _has(row, "account", "department", "purpose") and _recent(row, today, 90)
    return _has(row, "title", "vendor", "version", "purpose") and _recent(row, today, 30) and _supported(row, today)


def _entries(data, key):
    rows = data[key]
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Inventário incompleto.")
    return rows


def review(data: dict) -> dict:
    today = datetime.now(UTC).date()
    groups = {name: _entries(data, name) for name in ("assets", "software", "services")}
    ids = {item["id"] for item in groups["assets"]}
    references = groups["software"] + groups["services"]
    if len(ids) != len(groups["assets"]) or any(row.get("asset") not in ids for row in references):
        raise ValueError("Vínculo de ativo ausente ou ambíguo.")
    issues = {name: sum(not _valid(row, name, today) for row in rows) for name, rows in groups.items()}
    return {"totais": {name: len(rows) for name, rows in groups.items()},
            "revisar": issues, "pendencias": sum(issues.values())}


def reconcile_accounts(database_path: Path) -> dict:
    from app.database import get_connection
    from app.services.access_policy import authorized, read_grants
    grants = read_grants()
    with get_connection(database_path) as db:
        rows = db.execute("SELECT username, role, unit_id FROM users WHERE is_active").fetchall()
    users = {r["username"] for r in rows}
    invalid = sum(not authorized(grants.get(r["username"]), r["username"], r["role"], r["unit_id"]) for r in rows)
    pending = sum(_current(grants[name], name) for name in set(grants) - users)
    return {"ativas": len(rows), "sem_autorizacao": invalid, "sem_conta_ativa": pending, "divergencias": invalid + pending}


def _current(item, username):
    from app.services.access_policy import authorized
    return isinstance(item, dict) and authorized(item, username, item.get("role"), item.get("unit_id"))


def _load(path):
    return review(read_restricted(path, 4194304))


def _report(args):
    if args.accounts:
        from app.config import DATABASE_PATH
        return reconcile_accounts(DATABASE_PATH)
    if args.file:
        return _load(args.file)
    return inventory(ROOT / "requirements.lock")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--accounts", action="store_true", help="Reconciliar contas ativas e concessões.")
    group.add_argument("--file", type=Path, help="Verificar inventário restrito de ativos.")
    args = parser.parse_args()
    try:
        report = _report(args)
    except Exception:
        print("Inventário indisponível. Confira o formato, a origem e as permissões.")
        return 2
    print(json.dumps(report, ensure_ascii=False))
    return int(bool(report.get("divergencias") or report.get("pendencias")))


if __name__ == "__main__":
    raise SystemExit(main())
