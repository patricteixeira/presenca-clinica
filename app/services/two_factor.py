"""Segundo fator de autenticação: TOTP (RFC 6238) e códigos de backup.

A verificação e o provisionamento usam ``pyotp`` (biblioteca madura) em vez de
implementar HMAC/contadores à mão. Os segredos TOTP são sensíveis e devem ser
cifrados em repouso pela camada de persistência (ver PatientService/DataProtector
para o padrão); este módulo lida apenas com a criptografia de uso único.

Os novos códigos usam 24 símbolos aleatórios e sal individual. A verificação
também aceita o formato curto protegido por PBKDF2 até o uso ou recadastro.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import secrets
import time
from math import isfinite
from datetime import UTC, datetime

import pyotp
import qrcode
import qrcode.image.svg

__all__ = [
    "generate_totp_secret",
    "verify_totp",
    "matching_totp_step",
    "provisioning_uri",
    "qr_svg",
    "generate_backup_codes",
    "hash_backup_code",
    "verify_backup_code",
    "normalize_backup_code",
]

_TOTP_DIGITS = 6
_BACKUP_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sem 0/O/1/I ambíguos
_BACKUP_CODE_LENGTH = 24
# PBKDF2 dos códigos de backup: 100k iterações × até 10 códigos por tentativa
# fica em fração de segundo no login (fluxo raro e protegido por lockout),
# mas multiplica por ~100k o custo de varrer os 2^40 códigos num dump do banco.
_BACKUP_HASH_PREFIX = "pbkdf2_sha256"
_BACKUP_HASH_ITERATIONS = 100_000
_BACKUP_HASH_MAX_ITERATIONS = 10_000_000  # fail-closed para valor armazenado corrompido


def generate_totp_secret() -> str:
    """Gera um segredo TOTP base32 de 32 caracteres."""
    return pyotp.random_base32()


def verify_totp(secret: str, code: str) -> bool:
    """Confere o código sem consumir o passo. Para login, use o serviço de autenticação."""
    return matching_totp_step(secret, code) is not None


class ClockUnavailable(RuntimeError):
    """A fonte de tempo autenticada falhou ou divergiu além da tolerância."""


def trusted_instant(remote: float | None, local: float) -> datetime:
    if remote is None or not isfinite(remote) or not isfinite(local) or abs(remote - local) > 5:
        raise ClockUnavailable("Fonte de horário indisponível.")
    return datetime.fromtimestamp(remote, UTC)


def matching_totp_step(secret: str, code: str, *, instant: datetime | None = None) -> int | None:
    """Aceita só o intervalo corrente de 30 segundos, sem estender a validade."""
    cleaned = (code or "").strip().replace(" ", "")
    if len(cleaned) != _TOTP_DIGITS or not cleaned.isascii() or not cleaned.isdigit():
        return None
    try:
        totp = pyotp.TOTP(secret)
        instant = instant or datetime.fromtimestamp(time.time(), UTC)
        return totp.timecode(instant) if totp.verify(cleaned, for_time=instant) else None
    except (ValueError, TypeError, OverflowError):
        return None


def provisioning_uri(secret: str, *, account_name: str, issuer: str) -> str:
    """Monta a URI otpauth:// para o app autenticador (vira QR code)."""
    return pyotp.TOTP(secret).provisioning_uri(name=account_name, issuer_name=issuer)


def qr_svg(uri: str) -> str:
    """Renderiza a URI de provisionamento como um SVG inline (sem dependência de Pillow)."""
    image = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage)
    buffer = io.BytesIO()
    image.save(buffer)
    return buffer.getvalue().decode("utf-8")


def generate_backup_codes(count: int = 10) -> list[str]:
    """Gera ``count`` códigos de backup de uso único, em seis grupos de quatro símbolos."""
    codes: set[str] = set()
    while len(codes) < count:
        raw = "".join(secrets.choice(_BACKUP_CODE_ALPHABET) for _ in range(_BACKUP_CODE_LENGTH))
        codes.add("-".join(raw[i:i + 4] for i in range(0, len(raw), 4)))
    return sorted(codes)


def normalize_backup_code(code: str) -> str:
    """Normaliza um código de backup para comparação (sem espaços/hífens, maiúsculo)."""
    return (code or "").strip().upper().replace("-", "").replace(" ", "")


def hash_backup_code(code: str) -> str:
    """Hash salgado (PBKDF2-SHA256) da forma normalizada do código de backup.

    Cada chamada gera um salt novo — hashear o mesmo código duas vezes produz
    valores diferentes. A verificação, portanto, itera os hashes armazenados
    (ver ``verify_backup_code``), nunca compara por igualdade direta.
    """
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        normalize_backup_code(code).encode("utf-8"),
        salt,
        _BACKUP_HASH_ITERATIONS,
    )
    return "$".join(
        (
            _BACKUP_HASH_PREFIX,
            str(_BACKUP_HASH_ITERATIONS),
            base64.b64encode(salt).decode("ascii"),
            base64.b64encode(digest).decode("ascii"),
        )
    )


def verify_backup_code(code: str, code_hash: str) -> bool:
    """Verifica o código contra o hash armazenado (salgado atual ou legado).

    Formato atual: ``pbkdf2_sha256$<iterações>$<salt_b64>$<digest_b64>``.
    Resumos sem sal e parâmetros inválidos são recusados.
    """
    if not code_hash.startswith(_BACKUP_HASH_PREFIX + "$"):
        return False
    try:
        _, iterations_text, salt_b64, digest_b64 = code_hash.split("$")
        iterations = int(iterations_text)
        salt = base64.b64decode(salt_b64, validate=True)
        expected = base64.b64decode(digest_b64, validate=True)
    except (ValueError, TypeError):
        return False
    if not _BACKUP_HASH_ITERATIONS <= iterations <= _BACKUP_HASH_MAX_ITERATIONS or len(salt) < 16 or len(expected) != 32:
        return False
    calculated = hashlib.pbkdf2_hmac("sha256", normalize_backup_code(code).encode("utf-8"), salt, iterations)
    return hmac.compare_digest(calculated, expected)


# O verificador substituto faz o mesmo trabalho, mas nunca autoriza uma conta.
_EMPTY_SLOT = "$".join((_BACKUP_HASH_PREFIX, str(_BACKUP_HASH_ITERATIONS),
                        base64.b64encode(bytes(16)).decode(), base64.b64encode(bytes(32)).decode()))


def matching_backup(code: str, hashes: tuple[str, ...]) -> str | None:
    """Sempre percorre dez posições, inclusive depois de um código consumido."""
    values = hashes if len(hashes) <= 10 else ()
    slots = values + (_EMPTY_SLOT,) * (10 - len(values))
    checked = [verify_backup_code(code, slot) for slot in slots]
    matches = [value for value, accepted in zip(values, checked) if accepted]
    return matches[0] if len(matches) == 1 else None


def without_backup(values: list[str] | tuple[str, ...], matched: str) -> list[str]:
    """Confere o conjunto inteiro antes de confirmar um consumo exclusivo."""
    remaining = [item for item in values if not hmac.compare_digest(item.encode(), matched.encode())]
    if len(remaining) + 1 != len(values):
        raise ValueError("Reserva indisponível.")
    return remaining
