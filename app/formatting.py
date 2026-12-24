from __future__ import annotations

from datetime import UTC, datetime


def format_datetime_pt_br(value: str | None) -> str:
    """Formata data e hora em pt-BR."""
    clean = (value or "").strip()
    if not clean:
        return ""
    parsed = _parse_datetime_value(clean)
    if parsed is None:
        return clean
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone()
    return parsed.strftime("%d/%m/%y %H:%M")


def format_date_pt_br(value: str | None, *, short_year: bool = True) -> str:
    """Formata data em pt-BR."""
    clean = (value or "").strip()
    if not clean:
        return ""
    parsed = _parse_date_value(clean)
    if parsed is None:
        parsed_datetime = _parse_datetime_value(clean)
        if parsed_datetime is None:
            return clean
        parsed = parsed_datetime.date()
    return parsed.strftime("%d/%m/%y" if short_year else "%d/%m/%Y")


def normalize_birth_date_input(value: str | None) -> str:
    """Normaliza a data de nascimento informada."""
    clean = (value or "").strip()
    if not clean:
        return ""
    parsed = _parse_date_value(clean)
    if parsed is None:
        raise ValueError("Informe a data no formato brasileiro: dd/mm/aa ou dd/mm/aaaa.")
    return parsed.strftime("%d/%m/%Y")


def _parse_datetime_value(value: str) -> datetime | None:
    """Interpreta um valor de data e hora."""
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S%z",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d/%m/%y %H:%M:%S",
        "%d/%m/%y %H:%M",
    ):
        try:
            parsed = datetime.strptime(value, fmt)
            if fmt.endswith("Z"):
                return parsed.replace(tzinfo=UTC)
            return parsed
        except ValueError:
            continue
    return None


def _parse_date_value(value: str):
    """Interpreta um valor de data."""
    clean = value.strip()
    if not clean:
        return None
    if "/" in clean:
        parts = clean.split("/")
        if len(parts) == 3 and all(part.isdigit() for part in parts):
            day = int(parts[0])
            month = int(parts[1])
            raw_year = parts[2]
            if len(raw_year) == 2:
                year = _expand_two_digit_year(int(raw_year))
            elif len(raw_year) == 4:
                year = int(raw_year)
            else:
                return None
            return datetime(year, month, day).date()
    try:
        return datetime.strptime(clean, "%Y-%m-%d").date()
    except ValueError:
        return None


def _expand_two_digit_year(year: int) -> int:
    """Expande ano com dois dígitos."""
    current_two_digit_year = datetime.now().year % 100
    century = 1900 if year > current_two_digit_year else 2000
    return century + year
