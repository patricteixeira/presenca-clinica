"""Primitivas de segurança usadas por autenticação e sessões."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets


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
