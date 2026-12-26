"""Conferência offline de comprovantes. Não altera banco ou arquivos."""

import json
from pathlib import Path

from app.config import DATABASE_PATH
from app.database import get_connection
from app.services.attendance_receipts import AttendanceReceiptArchive
from app.services.data_protection import DataProtectionError


def _check(row, archive, referenced) -> str:
    stored = archive.data_protector.decrypt_text(row["exported_file"], purpose="attendance_record.exported_file")
    if not stored:
        return "missing" if row["is_active"] else ""
    path = archive.resolve_receipt_path(stored)
    if not path or not path.is_file():
        return "missing"
    referenced.add(path)
    archive.read_for_record(stored, row["id"])
    return "verified"


def _classify(row, archive, referenced):
    try:
        return _check(row, archive, referenced)
    except (DataProtectionError, OSError, ValueError):
        return "unreadable"


def inspect_archive(path: Path, archive: AttendanceReceiptArchive) -> dict[str, int]:
    if not archive.exports_dir.is_dir():
        raise OSError("Volume indisponível para conferência.")
    result = dict(verified=0, missing=0, unreadable=0, pending=0, orphan=0)
    referenced: set[Path] = set()
    with get_connection(path) as db:
        rows = db.execute("SELECT a.id, a.exported_file, p.is_active FROM attendance_records a "
                          "JOIN patients p ON p.id = a.patient_id")
        _inspect_rows(rows, archive, referenced, result)
    root = archive.exports_dir
    result["pending"] = sum(1 for _ in root.rglob("*.brec.pending-delete"))
    result["orphan"] = sum(1 for item in root.rglob("*.brec") if item.resolve() not in referenced)
    return result


def _inspect_rows(rows, archive, referenced, result):
    for row in rows:
        status = _classify(row, archive, referenced)
        result[status] = result.get(status, 0) + 1
    result.pop("", None)


def main() -> int:
    try:
        result = inspect_archive(DATABASE_PATH, AttendanceReceiptArchive())
    except Exception:
        print("Conferência indisponível. Verifique a base, a chave e o volume.")
        return 2
    print(json.dumps(result, sort_keys=True))
    return int(any(value for key, value in result.items() if key != "verified"))


if __name__ == "__main__":
    raise SystemExit(main())
