"""Envelope autenticado de software para ambientes sem DPAPI disponível.

Versão 1 (soft:v1) — legado: XOR-keystream HMAC-SHA256 + tag HMAC-SHA256 separada.
  - Leitura limitada a ambientes de migração fora da produção.

Versão 2 (soft:v2) — atual: AES-256-GCM com AAD de contexto.
  - Todas as novas proteções usam v2.
  - Migrar os dados anteriores em ambiente isolado antes de entrar em produção.
"""

from __future__ import annotations

import hashlib
import hmac
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import APP_ENV

# Marcadores de versão no início de cada blob cifrado.
_MARKER_V1 = b"soft:v1\n"
_MARKER_V2 = b"soft:v2\n"

# Exportado para uso externo (compatibilidade com código que referenciava o nome antigo).
SOFTWARE_PAYLOAD_MARKER = _MARKER_V1


def is_software_envelope_payload(payload: bytes) -> bool:
    """Informa se o blob foi produzido pelo envelope de software (v1 ou v2).

    Usado pelo DataProtector para decidir o algoritmo de leitura pelo conteúdo
    do blob — blobs DPAPI têm cabeçalho binário próprio e nunca começam com
    estes marcadores ASCII.
    """
    return payload.startswith(_MARKER_V2) or payload.startswith(_MARKER_V1)


def protect_with_software_envelope(
    payload: bytes,
    *,
    purpose: str,
    scope: str,
    context_label: str,
    secret_key: str,
) -> bytes:
    """Protege o payload com AES-256-GCM (envelope v2).

    Formato do blob: marker(8) | nonce(12) | ciphertext+tag(n+16)
    O contexto (context_label, purpose, scope) é vinculado como AAD — impede
    que um blob seja reutilizado em um contexto diferente.
    """
    aes_key = _derive_aes_key(
        purpose=purpose,
        scope=scope,
        context_label=context_label,
        secret_key=secret_key,
    )
    nonce = os.urandom(12)  # 96 bits — nonce recomendado para AES-GCM
    aad = _context_aad(context_label=context_label, purpose=purpose, scope=scope)
    ciphertext_and_tag = AESGCM(aes_key).encrypt(nonce, payload, aad)
    return _MARKER_V2 + nonce + ciphertext_and_tag


def unprotect_with_software_envelope(
    payload: bytes,
    *,
    purpose: str,
    scope: str,
    context_label: str,
    secret_key: str,
) -> bytes:
    """Valida e desprotege o payload.

    Suporta blobs v1 (legado, XOR+HMAC) e v2 (AES-256-GCM).
    """
    if payload.startswith(_MARKER_V2):
        return _unprotect_v2(
            payload,
            purpose=purpose,
            scope=scope,
            context_label=context_label,
            secret_key=secret_key,
        )
    if payload.startswith(_MARKER_V1) and APP_ENV != "production":
        return _unprotect_v1(
            payload,
            purpose=purpose,
            scope=scope,
            context_label=context_label,
            secret_key=secret_key,
        )
    raise ValueError("Formato de arquivo criptografado inválido.")


# ---------------------------------------------------------------------------
# Internos — v2 (AES-256-GCM)
# ---------------------------------------------------------------------------

def _derive_aes_key(
    *,
    purpose: str,
    scope: str,
    context_label: str,
    secret_key: str,
) -> bytes:
    """Deriva uma chave AES-256 de 32 bytes para o envelope v2."""
    clean_secret = (secret_key or "").strip()
    if not clean_secret:
        raise RuntimeError(
            "Envelope de software exige APP_SECRET_KEY não-vazia para derivar as chaves."
        )
    base_key = hashlib.sha256(
        f"{context_label.strip()}|{purpose.strip()}|{scope.strip()}|{clean_secret}".encode("utf-8")
    ).digest()
    # Label específica para v2 — chave diferente da v1 (sem risco de cross-version mix).
    return hmac.new(base_key, b"aes-256-gcm-v2", hashlib.sha256).digest()


def _context_aad(*, context_label: str, purpose: str, scope: str) -> bytes:
    """Monta o Additional Authenticated Data que vincula o blob ao seu contexto."""
    return f"{context_label.strip()}|{purpose.strip()}|{scope.strip()}".encode("utf-8")


def _unprotect_v2(
    payload: bytes,
    *,
    purpose: str,
    scope: str,
    context_label: str,
    secret_key: str,
) -> bytes:
    """Decifra e verifica um blob AES-256-GCM (v2)."""
    header_size = len(_MARKER_V2)
    nonce_size = 12
    # ciphertext mínimo = 0 bytes de dado + 16 bytes de tag GCM.
    min_size = header_size + nonce_size + 16
    if len(payload) < min_size:
        raise ValueError("Formato de arquivo criptografado inválido.")
    nonce = payload[header_size : header_size + nonce_size]
    ciphertext_and_tag = payload[header_size + nonce_size :]
    aes_key = _derive_aes_key(
        purpose=purpose,
        scope=scope,
        context_label=context_label,
        secret_key=secret_key,
    )
    aad = _context_aad(context_label=context_label, purpose=purpose, scope=scope)
    try:
        return AESGCM(aes_key).decrypt(nonce, ciphertext_and_tag, aad)
    except Exception:
        raise ValueError(
            "Falha ao descriptografar os dados com o escopo ou contexto criptografico atual/legado."
        )


# ---------------------------------------------------------------------------
# Internos — v1 legado (XOR+HMAC-SHA256 Encrypt-then-MAC)
# ---------------------------------------------------------------------------

def _unprotect_v1(
    payload: bytes,
    *,
    purpose: str,
    scope: str,
    context_label: str,
    secret_key: str,
) -> bytes:
    """Decifra e verifica um blob v1 legado (XOR-keystream + tag HMAC-SHA256).

    Mantido exclusivamente para compatibilidade retroativa.
    Não deve ser usado para novas cifras.
    """
    header_size = len(_MARKER_V1)
    minimum_size = header_size + 16 + hashlib.sha256().digest_size
    if len(payload) < minimum_size:
        raise ValueError("Formato de arquivo criptografado inválido.")
    nonce = payload[header_size : header_size + 16]
    tag_start = header_size + 16
    tag_end = tag_start + hashlib.sha256().digest_size
    expected_tag = payload[tag_start:tag_end]
    ciphertext = payload[tag_end:]
    encryption_key, authentication_key = _derive_v1_keys(
        purpose=purpose,
        scope=scope,
        context_label=context_label,
        secret_key=secret_key,
    )
    calculated_tag = hmac.new(authentication_key, nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(expected_tag, calculated_tag):
        raise ValueError(
            "Falha ao descriptografar os dados com o escopo ou contexto criptografico atual/legado."
        )
    return _xor_keystream(ciphertext, key=encryption_key, nonce=nonce)


def _derive_v1_keys(
    *,
    purpose: str,
    scope: str,
    context_label: str,
    secret_key: str,
) -> tuple[bytes, bytes]:
    """Deriva as chaves de cifra e autenticação para o envelope v1 legado."""
    clean_secret = (secret_key or "").strip()
    if not clean_secret:
        raise RuntimeError(
            "Envelope de software exige APP_SECRET_KEY não-vazia para derivar as chaves."
        )
    base_key = hashlib.sha256(
        f"{context_label.strip()}|{purpose.strip()}|{scope.strip()}|{clean_secret}".encode("utf-8")
    ).digest()
    encryption_key = hmac.new(base_key, b"enc", hashlib.sha256).digest()
    authentication_key = hmac.new(base_key, b"auth", hashlib.sha256).digest()
    return encryption_key, authentication_key


def _xor_keystream(payload: bytes, *, key: bytes, nonce: bytes) -> bytes:
    """Aplica o fluxo pseudoaleatório do envelope v1 legado."""
    output = bytearray()
    counter = 0
    while len(output) < len(payload):
        block = hmac.new(
            key,
            nonce + counter.to_bytes(4, "big"),
            hashlib.sha256,
        ).digest()
        output.extend(block)
        counter += 1
    return bytes(
        byte ^ mask for byte, mask in zip(payload, output[: len(payload)], strict=False)
    )
