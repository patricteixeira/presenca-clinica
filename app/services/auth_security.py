"""Primitivas de segurança usadas por autenticação e sessões."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, date, datetime
import unicodedata
from pathlib import Path

from app.config import external_file


class AuthSecurityService:
    """Encapsula hash de senha e assinatura de tokens."""

    def __init__(
        self,
        *,
        secret_key: str,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.secret_key = secret_key.strip()

    # M-02: OWASP Password Storage Cheat Sheet (rev. 2023) recomenda 600.000+ iterações
    # para PBKDF2-SHA256. O número antigo (210.000) vinha do ASP.NET Core 5 e ficou para
    # trás. `verify_password` aceita hashes antigos dentro do piso seguro, então hashes
    # legados seguem válidos sem aceitar contagens adulteradas para 1 iteração.
    PBKDF2_ITERATIONS = 600_000
    MIN_PBKDF2_ITERATIONS = 100_000
    MAX_PBKDF2_ITERATIONS = 1_200_000
    DUMMY_PASSWORD_HASH = (
        "pbkdf2_sha256$600000$AAAAAAAAAAAAAAAAAAAAAA==$"
        "5T7JV3UxVw7GZaXkS8xVjLJTKrdMj3KNSsR1sLkR/GI="
    )

    def hash_password(self, password: str) -> str:
        """Calcula o hash de senha."""
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            self.PBKDF2_ITERATIONS,
        )
        return "$".join(
            [
                "pbkdf2_sha256",
                str(self.PBKDF2_ITERATIONS),
                base64.b64encode(salt).decode("utf-8"),
                base64.b64encode(digest).decode("utf-8"),
            ]
        )

    def verify_password(self, password: str, encoded: str) -> bool:
        """Verifica senha."""
        try:
            algorithm, iterations_text, salt_text, digest_text = encoded.split("$", 3)
            if algorithm != "pbkdf2_sha256":
                return False
            iterations = int(iterations_text)
            if (
                iterations < self.MIN_PBKDF2_ITERATIONS
                or iterations > self.MAX_PBKDF2_ITERATIONS
            ):
                return False
            salt = base64.b64decode(salt_text.encode("utf-8"))
            expected = base64.b64decode(digest_text.encode("utf-8"))
        except (ValueError, TypeError, binascii.Error):
            return False

        candidate = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            iterations,
        )
        return hmac.compare_digest(candidate, expected)

    def fake_verify(self, password: str) -> None:
        """Executa uma verificação fictícia para reduzir vazamento de tempo."""
        self.verify_password(password, self.DUMMY_PASSWORD_HASH)

    def hash_session_token(self, token: str) -> str:
        """Calcula o hash do token de sessão."""
        if not self.secret_key:
            raise RuntimeError(
                "APP_SECRET_KEY é obrigatória para operação segura das sessões."
            )
        return hmac.new(
            self.secret_key.encode("utf-8"),
            token.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def sign_value(self, value: str) -> str:
        """Assina um valor."""
        if not self.secret_key:
            raise RuntimeError(
                "APP_SECRET_KEY é obrigatória para operação segura das sessões."
            )
        return hmac.new(
            self.secret_key.encode("utf-8"),
            value.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()


@dataclass(frozen=True, repr=False)
class PasswordDenylist:
    hashes: frozenset[bytes]
    issued: date | None

    def check_age(self) -> None:
        if self.issued is not None and not 0 <= (_today() - self.issued).days <= 90:
            raise RuntimeError("Atualize as listas de proteção de senhas.")


def _today() -> date:
    return datetime.now(UTC).date()


def _manifest(location: str) -> dict:
    with Path(location + ".json").open("rb") as stream:
        raw = stream.read(8193)
    if len(raw) > 8192:
        raise ValueError
    info = json.loads(raw.decode("utf-8"))
    if not isinstance(info, dict) or (info.get("min_length"), info.get("max_length")) != (12, 128):
        raise ValueError
    return info


def _check_source(source: dict, digest: str) -> None:
    if not isinstance(source, dict) or not isinstance(source.get("source"), str):
        raise ValueError
    if not source["source"].strip() or digest != source.get("sha256"):
        raise ValueError


def _read_hashes(path: Path, minimum: int, source: dict | None) -> set[bytes]:
    if not path.is_file() or path.stat().st_size > 67108864:
        raise ValueError
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        values = _parse_hashes(stream, digest)
    if len(values) < minimum:
        raise ValueError
    if source is not None:
        _check_source(source, digest.hexdigest())
    return values


def _parse_hashes(stream, digest) -> set[bytes]:
    hashes = set()
    while line := stream.readline(67):
        hashes.add(_decode_hash(line))
        digest.update(line)
    return hashes


def _decode_hash(line: bytes) -> bytes:
    if not re.fullmatch(rb"[a-fA-F0-9]{64}(?:\r?\n)?", line):
        raise ValueError
    return bytes.fromhex(line.decode("ascii"))


def load_password_denylist(location: str, *, required: bool) -> PasswordDenylist:
    """Exige procedência declarada, integridade e vigência das duas fontes em produção."""
    if not location and not required:
        return PasswordDenylist(frozenset(), None)
    try:
        return _load_lists(location, required)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        raise RuntimeError("Revise APP_PASSWORD_DENYLIST, manifesto e listas de proteção de senhas.") from None


def _load_lists(location: str, required: bool) -> PasswordDenylist:
    if not required:
        return PasswordDenylist(frozenset(_read_hashes(Path(location), 3000, None)), None)
    if not all(external_file(Path(location + suffix)) for suffix in ("", ".json", ".breached")):
        raise ValueError
    info = _manifest(location)
    values = _read_hashes(Path(location), 3000, info["common"] or {})
    values.update(_read_hashes(Path(location + ".breached"), 1, info["breached"] or {}))
    bundle = PasswordDenylist(frozenset(values), date.fromisoformat(info["issued"]))
    bundle.check_age()
    return bundle


def _context_word(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return "".join(c for c in decomposed if c.isalpha())


def validate_new_password(value: str, username: str, denied: PasswordDenylist) -> None:
    """Normaliza somente para a decisão de bloqueio. A derivação recebe o texto original."""
    denied.check_age()
    if not 12 <= len(value) <= 128:
        raise ValueError("A senha deve possuir entre 12 e 128 caracteres.")
    blocked = {"presencaclinica", "clinicamedica", "biometria", "administrador", "password", "senha", "recepcao"}
    if _context_word(username):
        blocked.add(_context_word(username))
    if not value.strip() or _context_word(value) in blocked or hashlib.sha256(value.encode()).digest() in denied.hashes:
        raise ValueError("Escolha uma senha diferente, sem referências previsíveis à conta ou ao sistema.")
