"""Testes do serviço de segundo fator (TOTP + códigos de backup)."""

from __future__ import annotations

import base64
import unittest

import pyotp

from app.config import APP_TITLE
from app.services import two_factor


class TotpSecretTests(unittest.TestCase):
    def test_generated_secret_is_valid_base32(self) -> None:
        secret = two_factor.generate_totp_secret()
        self.assertEqual(len(secret), 32)
        # base32 precisa decodificar sem erro.
        base64.b32decode(secret)

    def test_secrets_are_unique(self) -> None:
        self.assertNotEqual(
            two_factor.generate_totp_secret(), two_factor.generate_totp_secret()
        )


class TotpVerificationTests(unittest.TestCase):
    def test_only_current_totp_step_is_valid(self) -> None:
        from unittest.mock import patch

        secret = two_factor.generate_totp_secret()
        otp = pyotp.TOTP(secret)
        instant = 1_800_000_000
        with patch("app.services.two_factor.time.time", return_value=instant):
            self.assertTrue(two_factor.verify_totp(secret, otp.at(instant)))
            self.assertFalse(two_factor.verify_totp(secret, otp.at(instant - 30)))
            self.assertFalse(two_factor.verify_totp(secret, otp.at(instant + 30)))

    def test_accepts_current_code(self) -> None:
        secret = two_factor.generate_totp_secret()
        code = pyotp.TOTP(secret).now()
        self.assertTrue(two_factor.verify_totp(secret, code))

    def test_accepts_code_with_surrounding_whitespace(self) -> None:
        secret = two_factor.generate_totp_secret()
        code = pyotp.TOTP(secret).now()
        self.assertTrue(two_factor.verify_totp(secret, f"  {code} "))

    def test_rejects_code_from_other_secret(self) -> None:
        secret = two_factor.generate_totp_secret()
        other_code = pyotp.TOTP(two_factor.generate_totp_secret()).now()
        # Probabilidade de colisão ~1e-6; aceitável para o contrato.
        self.assertFalse(two_factor.verify_totp(secret, other_code))

    def test_rejects_malformed_codes_without_raising(self) -> None:
        secret = two_factor.generate_totp_secret()
        for bad in ("", "abc", "12345", "1234567", "abcdef"):
            self.assertFalse(two_factor.verify_totp(secret, bad))


class ProvisioningTests(unittest.TestCase):
    def test_provisioning_uri_has_issuer_account_and_secret(self) -> None:
        secret = two_factor.generate_totp_secret()
        uri = two_factor.provisioning_uri(
            secret, account_name="ana.recepcao", issuer=APP_TITLE
        )
        self.assertTrue(uri.startswith("otpauth://totp/"))
        self.assertIn("ana.recepcao", uri)
        self.assertIn("Presen%C3%A7a%20Cl%C3%ADnica", uri)
        self.assertIn(f"secret={secret}", uri)

    def test_qr_svg_returns_svg_markup(self) -> None:
        uri = two_factor.provisioning_uri(
            two_factor.generate_totp_secret(), account_name="x", issuer="y"
        )
        svg = two_factor.qr_svg(uri)
        self.assertIn("<svg", svg)


class BackupCodeTests(unittest.TestCase):
    def test_generates_requested_count_of_unique_codes(self) -> None:
        codes = two_factor.generate_backup_codes(10)
        self.assertEqual(len(codes), 10)
        self.assertEqual(len(set(codes)), 10)
        for code in codes:
            self.assertRegex(code, r"^[A-Z2-9]{4}(-[A-Z2-9]{4}){5}$")

    def test_hash_roundtrip_matches_and_is_case_format_insensitive(self) -> None:
        code = two_factor.generate_backup_codes(1)[0]
        digest = two_factor.hash_backup_code(code)
        self.assertTrue(two_factor.verify_backup_code(code, digest))
        # Tolerante a espaços/maiúsculas-minúsculas/hífens de digitação.
        noisy = f" {code.lower()} "
        self.assertTrue(two_factor.verify_backup_code(noisy, digest))

    def test_wrong_code_does_not_match(self) -> None:
        digest = two_factor.hash_backup_code(two_factor.generate_backup_codes(1)[0])
        self.assertFalse(two_factor.verify_backup_code("AAAA-BBBB", digest))

    def test_hash_is_not_plaintext(self) -> None:
        code = two_factor.generate_backup_codes(1)[0]
        self.assertNotIn(code.replace("-", ""), two_factor.hash_backup_code(code))


class SaltedBackupCodeHashTests(unittest.TestCase):
    """Apenas códigos protegidos por PBKDF2 com sal individual são aceitos."""

    def test_hash_is_salted_per_invocation(self) -> None:
        """Hashear o mesmo código duas vezes produz valores diferentes (salt novo)."""
        first = two_factor.hash_backup_code("ABCD-EFGH")
        second = two_factor.hash_backup_code("ABCD-EFGH")
        self.assertNotEqual(first, second)
        # Ambos verificam contra o código original.
        self.assertTrue(two_factor.verify_backup_code("ABCD-EFGH", first))
        self.assertTrue(two_factor.verify_backup_code("ABCD-EFGH", second))

    def test_hash_declares_pbkdf2_format(self) -> None:
        """O hash gravado declara algoritmo/iterações/salt (formato autodescritivo)."""
        digest = two_factor.hash_backup_code("ABCD-EFGH")
        self.assertTrue(digest.startswith("pbkdf2_sha256$"))
        self.assertEqual(len(digest.split("$")), 4)

    def test_legacy_unsalted_sha256_hash_is_refused(self) -> None:
        """O formato antigo sem sal não deve liberar uma sessão."""
        import hashlib

        legacy = hashlib.sha256(b"ABCDEFGH").hexdigest()
        self.assertFalse(two_factor.verify_backup_code(" abcd-efgh ", legacy))
        self.assertFalse(two_factor.verify_backup_code("AAAA-BBBB", legacy))

    def test_malformed_stored_hash_fails_closed(self) -> None:
        """Valor armazenado corrompido nunca valida (e não levanta exceção)."""
        for malformed in (
            "pbkdf2_sha256$abc$notbase64$x",
            "pbkdf2_sha256$100000$$",
            "pbkdf2_sha256$0$AAAA$AAAA",
            "",
        ):
            self.assertFalse(two_factor.verify_backup_code("ABCD-EFGH", malformed))


if __name__ == "__main__":
    unittest.main()
