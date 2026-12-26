"""Calcula prazos de tratamento sem imprimir o conteúdo dos relatos."""

import argparse
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import re
from statistics import mean

from app.services.restricted_json import read_restricted

DEADLINES = {"critical": 3, "high": 7, "medium": 30, "low": 90}
FIELDS = {"id", "owner", "asset", "severity", "reported", "triaged", "fixed", "verified", "cause", "version", "evidence"}


def _timeline(issue: dict, now: datetime) -> list[datetime]:
    stages = ("reported", "triaged", "fixed", "verified")
    keys = [key for key in stages if key in issue]
    if not keys or tuple(keys) != stages[:len(keys)]:
        raise ValueError("Etapa ausente.")
    dates = [datetime.fromisoformat(issue[k]) for k in keys]
    if any(not d.tzinfo or d > now for d in dates) or dates != sorted(dates):
        raise ValueError("Cronologia inválida.")
    return dates


def _check(issue: dict, now: datetime) -> dict:
    if not isinstance(issue, dict) or set(issue) - FIELDS or issue["severity"] not in DEADLINES:
        raise ValueError("Verifique os campos do registro.")
    dates = _timeline(issue, now)
    required = {"id", "asset", "owner"} | ({"cause", "version", "evidence"} if len(dates) == 4 else set())
    references = set(issue) - {"reported", "triaged", "fixed", "verified"}
    if not required.issubset(issue) or not all(_reference(issue[k]) for k in references):
        raise ValueError("Referências inválidas ou ausentes.")
    deadline = dates[0] + timedelta(days=DEADLINES[issue["severity"]])
    overdue = (dates[2] if len(dates) >= 3 else now) > deadline
    pending = len(dates) != 4
    block = pending and (issue["severity"] in ("critical", "high") or now > deadline)
    return {"open": pending, "late": overdue, "blocked": block, "dates": dates}


def _reference(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", value))


def _hours(results, index):
    times = [(item["dates"][index] - item["dates"][0]).total_seconds() for item in results if len(item["dates"]) > index]
    return round(mean(times) / 3600, 2) if times else None


def summarize(items: list[dict], now: datetime) -> dict:
    if not isinstance(items, list) or not items:
        raise ValueError("O histórico precisa conter registros.")
    results = [_check(issue, now) for issue in items]
    if len({issue["id"] for issue in items}) != len(items):
        raise ValueError("Identificador duplicado.")
    pending = sum(r["open"] for r in results)
    return {"abertos": pending, "corrigidos": len(items) - pending, "vencidos": sum(r["late"] for r in results),
            "bloqueiam": sum(r["blocked"] for r in results), "media_horas_triagem": _hours(results, 1),
            "media_horas_correcao": _hours(results, 2), "media_horas_verificacao": _hours(results, 3)}


def _read(path):
    return read_restricted(path, 1048576)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        result = summarize(_read(args.path), datetime.now(UTC))
    except (ValueError, KeyError, TypeError, OSError, RecursionError, OverflowError):
        print("Não foi possível validar o histórico.")
        return 2
    print(json.dumps(result))
    return int(bool(result["bloqueiam"]))


if __name__ == "__main__":
    raise SystemExit(main())
