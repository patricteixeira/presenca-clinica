"""Identidade do terminal validada pelo conector TLS e postura publicada pelo gestor."""

from datetime import UTC, datetime
import json
import math
import os
from pathlib import Path
import re

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes


def certificate_id(environ: dict) -> str:
    """Somente variáveis nativas WSGI. O conector valida cadeia, uso e revogação."""
    pem = environ.get("SSL_CLIENT_CERT")
    if environ.get("SSL_CLIENT_VERIFY") != "SUCCESS" or not isinstance(pem, str) or len(pem) > 8192:
        return ""
    try:
        cert = x509.load_pem_x509_certificate(pem.encode("ascii"))
    except (ValueError, UnsupportedAlgorithm):
        return ""
    if not cert.not_valid_before_utc <= datetime.now(UTC) < cert.not_valid_after_utc:
        return ""
    return cert.fingerprint(hashes.SHA256()).hex()


def _unique(items):
    obj = dict(items)
    if len(items) != len(obj):
        raise ValueError("Chave duplicada na política de terminais.")
    return obj


def _policy_entry(fingerprint: str) -> dict:
    location = Path(os.environ.get("APP_DEVICE_POLICY_FILE", ""))
    if not location.is_absolute() or not location.is_file():
        return {}
    with location.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        return {}
    report = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    return report.get(fingerprint, {}) if isinstance(report, dict) else {}


def compliant(fingerprint: str, user_id: int, now: float) -> bool:
    """Qualquer falha ou atestado obsoleto impede o acesso administrativo."""
    if not re.fullmatch("[0-9a-f]{64}", fingerprint) or not math.isfinite(now):
        return False
    try:
        entry = _policy_entry(fingerprint)
    except (OSError, ValueError, RecursionError):
        return False
    if not isinstance(entry, dict) or type(entry.get("user_id")) is not int or entry["user_id"] != user_id:
        return False
    if user_id <= 0 or type(entry.get("checked_at")) is not int or not 0 <= now - entry["checked_at"] <= 300:
        return False
    return all(entry.get(key) is True for key in ("managed", "patched", "encrypted"))
