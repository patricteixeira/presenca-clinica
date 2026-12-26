"""Revisão agregada de retenção, sem exportar cadastros ou remover dados assistenciais."""

import argparse
from datetime import timedelta
import json
from pathlib import Path

from app.config import DATABASE_PATH
from app.database import get_connection
from app.services.auth_common import _as_timestamp, _now_utc
from app.services.auth_service import AuthService


def _cutoff(now, days: int) -> str:
    if type(days) is not int or not 1 <= days <= 36500:
        raise ValueError("Informe um período de 1 a 36500 dias.")
    return _as_timestamp(now - timedelta(days=days))


def review(database_path: Path, days: int, *, receipts_days: int | None = None,
           events_days: int | None = None) -> dict:
    """Contagem por categoria e prazo, em uma única visão transacional."""
    now = _now_utc()
    cutoff = _cutoff(now, days)
    receipts = _cutoff(now, receipts_days) if receipts_days is not None else cutoff
    events = _cutoff(now, events_days) if events_days is not None else cutoff
    counts = _counts(database_path, cutoff, receipts, events)
    report = {"antes_de_utc": cutoff, **counts}
    if receipts_days is not None or events_days is not None:
        report["cortes_utc"] = {"comprovantes": receipts, "eventos": events}
    return report


def _counts(database_path, cutoff, receipts, events):
    with get_connection(database_path) as db:
        return db.execute("""
            SELECT
              (SELECT count(*) FROM patients p
               WHERE p.is_active AND p.created_at < %s AND p.updated_at < %s
                 AND NOT EXISTS (SELECT 1 FROM attendance_records a
                                 WHERE a.patient_id = p.id AND a.check_in_at >= %s)) AS cadastros,
              count(*) FILTER (WHERE check_in_at < %s) AS presencas,
              count(*) FILTER (WHERE check_in_at < %s AND exported_file <> '') AS comprovantes,
              (SELECT count(*) FROM audit_logs WHERE created_at < %s) AS eventos
            FROM attendance_records WHERE check_in_at < %s
        """, (cutoff, cutoff, cutoff, cutoff, receipts, events, max(cutoff, receipts))).fetchone()


def cleanup_expired(database_path: Path) -> None:
    service = AuthService(database_path=database_path, initialize_runtime=False)
    service.cleanup_expired_sessions()
    service.cleanup_login_throttles()
    service.controls.cleanup()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, required=True, help="Idade em dias para a contagem, de 1 a 36500.")
    parser.add_argument("--receipts-days", type=int, help="Prazo de revisão dos comprovantes em dias.")
    parser.add_argument("--events-days", type=int, help="Prazo de revisão da auditoria em dias.")
    parser.add_argument("--cleanup-expired", action="store_true", help="Limpar apenas controles técnicos vencidos.")
    options = parser.parse_args()
    try:
        report = review(DATABASE_PATH, options.days, receipts_days=options.receipts_days,
                        events_days=options.events_days)
    except ValueError as exc:
        parser.error(str(exc))
    if options.cleanup_expired:
        cleanup_expired(DATABASE_PATH)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
