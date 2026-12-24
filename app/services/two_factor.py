"""Segundo fator de autenticação: TOTP (RFC 6238) e códigos de backup.

A verificação e o provisionamento usam ``pyotp`` (biblioteca madura) em vez de
implementar HMAC/contadores à mão. Os segredos TOTP são sensíveis e devem ser
cifrados em repouso pela camada de persistência (ver PatientService/DataProtector
para o padrão); este módulo lida apenas com a criptografia de uso único.

Códigos de backup têm ~2^40 de entropia (8 caracteres de um alfabeto de 32) —
pouco para resistir a ataque offline sobre um hash rápido. São guardados como
PBKDF2-SHA256 com salt por código (formato autodescritivo
``pbkdf2_sha256$<iterações>$<salt>$<digest>``); hashes legados (SHA-256 hex puro)
continuam verificáveis para não invalidar códigos já emitidos.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import secrets

import pyotp
import qrcode
import qrcode.image.svg

__all__ = [
    "generate_totp_secret",
    "verify_totp",
    "provisioning_uri",
    "qr_svg",
    "generate_backup_codes",
    "hash_backup_code",
    "verify_backup_code",
    "normalize_backup_code",
]

# Janela de tolerância: aceita o código do passo anterior/seguinte (±30s) para
# absorver relógios levemente dessincronizados sem alargar a brecha.
_DEFAULT_VALID_WINDOW = 1
_TOTP_DIGITS = 6
_BACKUP_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sem 0/O/1/I ambíguos
_BACKUP_CODE_LENGTH = 8  # exibido como XXXX-XXXX
# PBKDF2 dos códigos de backup: 100k iterações × até 10 códigos por tentativa
# fica em fração de segundo no login (fluxo raro e protegido por lockout),
# mas multiplica por ~100k o custo de varrer os 2^40 códigos num dump do banco.
_BACKUP_HASH_PREFIX = "pbkdf2_sha256"
_BACKUP_HASH_ITERATIONS = 100_000
_BACKUP_HASH_MAX_ITERATIONS = 10_000_000  # fail-closed para valor armazenado corrompido


def generate_totp_secret() -> str:
    """Gera um segredo TOTP base32 de 32 caracteres."""
    return pyotp.random_base32()


def verify_totp(secret: str, code: str, *, valid_window: int = _DEFAULT_VALID_WINDOW) -> bool:
    """Confere um código TOTP de 6 dígitos, tolerando espaços ao redor.

    Retorna ``False`` (sem levantar) para entradas malformadas.
    """
    cleaned = (code or "").strip().replace(" ", "")
    if len(cleaned) != _TOTP_DIGITS or not cleaned.isdigit():
        return False
    try:
        return pyotp.TOTP(secret).verify(cleaned, valid_window=valid_window)
    except Exception:
        return False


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
    """Gera ``count`` códigos de backup de uso único, formatados como XXXX-XXXX."""
    codes: set[str] = set()
    while len(codes) < count:
        raw = "".join(secrets.choice(_BACKUP_CODE_ALPHABET) for _ in range(_BACKUP_CODE_LENGTH))
        codes.add(f"{raw[:4]}-{raw[4:]}")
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
    Formato legado (SHA-256 hex puro) segue aceito para não invalidar códigos
    emitidos antes do endurecimento. Entrada armazenada malformada nunca valida
    (fail-closed, sem levantar exceção).
    """
    if code_hash.startswith(_BACKUP_HASH_PREFIX + "$"):
        try:
            _, iterations_text, salt_b64, digest_b64 = code_hash.split("$")
            iterations = int(iterations_text)
            salt = base64.b64decode(salt_b64, validate=True)
            expected = base64.b64decode(digest_b64, validate=True)
        except (ValueError, TypeError):
            return False
        if iterations <= 0 or iterations > _BACKUP_HASH_MAX_ITERATIONS or not salt or not expected:
            return False
        calculated = hashlib.pbkdf2_hmac(
            "sha256",
            normalize_backup_code(code).encode("utf-8"),
            salt,
            iterations,
        )
        return hmac.compare_digest(calculated, expected)
    legacy_digest = hashlib.sha256(normalize_backup_code(code).encode("utf-8")).hexdigest()
    return hmac.compare_digest(legacy_digest, code_hash)
