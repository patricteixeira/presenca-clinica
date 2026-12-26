from __future__ import annotations

import os
import secrets
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

from app import config, database
from app.config import _resolve_secret_key


class ConfigTests(unittest.TestCase):
    """Agrupa testes automatizados de configuração."""
    def setUp(self) -> None:
        """Prepara o ambiente isolado necessário para cada teste."""
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        self.base_path = temp_root / f"config_{self._testMethodName}"
        if self.base_path.exists():
            shutil.rmtree(self.base_path, ignore_errors=True)
        self.base_path.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        """Remove os artefatos temporários gerados durante o teste."""
        shutil.rmtree(self.base_path, ignore_errors=True)

    def test_runtime_denies_invalid_production_options(self) -> None:
        from app import web

        with patch.object(web, "APP_ENV", "prodution"):
            self.assertRaisesRegex(RuntimeError, "APP_ENV", web._validate_runtime_environment)
        with patch.object(web, "APP_ENV", "production"), patch.object(web, "APP_REQUIRE_HTTPS", False):
            self.assertRaisesRegex(RuntimeError, "APP_REQUIRE_HTTPS", web._validate_runtime_environment)

    def test_runtime_denies_production_exceptions(self) -> None:
        from app import web

        secure = dict(
            APP_ENV="production", APP_PUBLIC_BASE_URL="https://demo.example.test", APP_REQUIRE_HTTPS=True,
            APP_FORCE_COOKIE_SECURE=True, APP_SECRET_KEY=secrets.token_hex(32), APP_ENCRYPT_DATA_AT_REST=True,
            APP_SETUP_ENABLED=False, APP_ALLOW_PLAINTEXT_AT_REST=False, APP_ALLOW_MOCK_BIOMETRICS=False,
            APP_BIOMETRIC_PROVIDER="tests:Conector",
        )
        with patch.multiple(web, **secure):
            web._validate_runtime_environment()
        for name in list(secure)[3:]:
            self._assert_unsafe_flag(web, secure, name)

    def _assert_unsafe_flag(self, web, secure, name) -> None:
        bad = "" if isinstance(secure[name], str) else not secure[name]
        with patch.multiple(web, **{**secure, name: bad}):
            self.assertRaisesRegex(RuntimeError, name, web._validate_runtime_environment)

    def test_ci_uses_ephemeral_database_credentials(self) -> None:
        workflow = Path(__file__).resolve().parents[1] / ".github/workflows/python-app.yml"
        text = workflow.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"POSTGRES_PASSWORD[:=]\s*[a-zA-Z0-9]")
        self.assertNotRegex(text, r"postgresql://\w+:[a-zA-Z0-9]")
        self.assertIn("127.0.0.1:5432:5432", text)

    def test_secure_cookies_are_host_only(self) -> None:
        import subprocess
        import sys

        command = (
            "from app import web_security as ws; "
            "print(ws.build_session_cookie('test', is_secure_request=True)); "
            "print(ws.build_login_csrf_cookie('test', is_secure_request=True))"
        )
        env = dict(os.environ, APP_FORCE_COOKIE_SECURE="true", APP_ENV="production",
                   APP_SECRET_KEY=secrets.token_hex(32), APP_SECRET_KEY_FILE="")
        lines = subprocess.check_output([sys.executable, "-c", command], env=env, text=True).splitlines()
        self.assertEqual(len(lines), 2)
        for cookie in lines:
            self.assertTrue(cookie.startswith("__Host-"))
            self.assertIn("Secure", cookie)
            self.assertIn("HttpOnly", cookie)
            self.assertIn("Path=/", cookie)
            self.assertNotIn("Domain=", cookie)

    def test_acceptance_password_list(self) -> None:
        import hashlib
        from app.services.auth_security import load_password_denylist, validate_new_password

        path = self.base_path / "local.txt"
        self.assertRaises(RuntimeError, load_password_denylist, "", required=True)
        path.write_text("incorreto", encoding="ascii")
        self.assertRaises(RuntimeError, load_password_denylist, str(path), required=True)
        entries = [hashlib.sha256(f"fixture-local-{i}".encode()).hexdigest() for i in range(3000)]
        path.write_text("\n".join(entries), encoding="ascii")
        hashes = load_password_denylist(str(path), required=False)
        self.assertRaises(ValueError, validate_new_password, "fixture-local-5", "teste", hashes)
        self.assertIsNone(validate_new_password("outra frase privada", "teste", hashes))

    def test_acceptance_parameters(self) -> None:
        from app.web_support import int_or_none, sanitize_next_path

        for raw in ["0", "2147483648", "٠١", "9" * 5000]:
            self.assertIsNone(int_or_none(raw))
        self.assertEqual(sanitize_next_path("/\\destino.invalid"), "/")
        self.assertRaises(RuntimeError, config._parse_public_base_url, "https://nome@exemplo.test")

    def test_acceptance_distribution(self) -> None:
        root = Path(__file__).resolve().parents[1]
        docker = (root / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("--require-hashes", docker)
        self.assertNotIn("COPY . .", docker)
        compose = (root / "docker-compose.yml").read_text(encoding="utf-8").split("\n  app:\n")[-1]
        self.assertNotIn("env_file:", compose)
        self.assertNotIn("POSTGRES_PASSWORD", compose)
        self.assertIn("presenca_web", compose)
        locked = (root / "requirements.lock").read_text(encoding="utf-8").splitlines()
        hashed = (root / "requirements-hashes.lock").read_text(encoding="utf-8").splitlines()
        self.assertEqual([s for s in locked if "==" in s], [s.split(" --hash=sha256:")[0] for s in hashed])

    def test_acceptance_postgres_boundary(self) -> None:
        from app.database import validate_production_dsn

        self.assertRaises(RuntimeError, validate_production_dsn, "postgresql://app@db/base")
        validate_production_dsn("postgresql://app@db/base?sslmode=verify-full&sslcertmode=require"
                                "&gssencmode=disable&sslrootcert=/ca&sslcert=/cert&sslkey=/key")

    def test_product_identity_is_independent(self) -> None:
        self.assertEqual(config.APP_TITLE, "Presença Clínica")
        self.assertEqual(config.APP_TAGLINE, "Frequência de pacientes")
        self.assertEqual(config.SESSION_COOKIE_NAME, "presenca_clinica_session")
        self.assertTrue(database._schema_name_for_path(self.base_path).startswith("pc_"))

    @unittest.skipIf(
        "APP_DATA_PROTECTION_CONTEXT" in os.environ or "APP_DATA_PROTECTION_LEGACY_CONTEXTS" in os.environ,
        "Contextos definidos pela instalação",
    )
    def test_default_protection_context_has_no_implicit_aliases(self) -> None:
        self.assertEqual(config.APP_DATA_PROTECTION_CONTEXT, "presenca-clinica.data.v1")
        self.assertEqual(config.APP_DATA_PROTECTION_LEGACY_CONTEXTS, ())

    def test_migration_statistics_stay_in_application_tables(self) -> None:
        with patch("app.database.get_connection") as connect:
            database.vacuum_database(self.base_path / "isolated.db")
        connection = connect.return_value.__enter__.return_value
        connection.execute.assert_called_once_with("ANALYZE patients, attendance_records")

    def test_database_requires_own_connection(self) -> None:
        """Uma variável de outro projeto jamais seleciona o banco principal."""
        with patch.dict(os.environ, {"APP_DATABASE_URL": "postgresql://example.invalid/outro"}, clear=True):
            self.assertRaisesRegex(RuntimeError, "PRESENCA_DATABASE_URL", database._resolve_target)
        url = "postgresql://example.invalid/presenca_clinica"
        with patch.dict(os.environ, {"PRESENCA_DATABASE_URL": url}, clear=True):
            self.assertEqual(database._resolve_target().url, url)

    def test_acceptance_production_limits(self) -> None:
        from app import web
        for name in ("SESSION_IDLE_MINUTES", "SESSION_ABSOLUTE_MINUTES", "RATE_LIMIT_SOURCE_REQUESTS"):
            with patch.object(web, name, 0):
                self.assertRaisesRegex(RuntimeError, name, web._validate_production)

    def test_acceptance_no_legacy_web_envelope(self) -> None:
        from app.services import data_protection_envelope as envelope
        with patch("app.services.data_protection_envelope.APP_ENV", "production"):
            with patch.object(envelope, "_unprotect_v1") as legacy:
                self.assertRaises(ValueError, envelope.unprotect_with_software_envelope,
                                  b"soft:v1\n", scope="user", context_label="test", purpose="field", secret_key="test")
        legacy.assert_not_called()

    def test_acceptance_local_key(self) -> None:
        from unittest.mock import patch
        key = self.base_path / "local.key"
        with patch("app.config.os.open", wraps=os.open) as opening:
            _resolve_secret_key("", app_env="development", secret_path=key)
        self.assertEqual(opening.call_args.args[2], 0o600)
        self.assertTrue(opening.call_args.args[1] & os.O_EXCL)
        key.write_text("", encoding="utf-8")
        self.assertRaises(RuntimeError, _resolve_secret_key, "", app_env="development", secret_path=key)

    def test_resolve_secret_key_reuses_configured_secret(self) -> None:
        """Valida que o resolvedor reaproveita o segredo configurado explicitamente."""
        secret_path = self.base_path / "app_secret.key"
        resolved = _resolve_secret_key(
            "segredo-fixo",
            app_env="development",
            secret_path=secret_path,
        )
        self.assertEqual(resolved, "segredo-fixo")
        self.assertFalse(secret_path.exists())

    def test_resolve_secret_key_persists_dev_fallback(self) -> None:
        """Valida que a resolução da chave secreta persiste o fallback de desenvolvimento."""
        secret_path = self.base_path / "app_secret.key"
        first = _resolve_secret_key(
            "",
            app_env="development",
            secret_path=secret_path,
        )
        second = _resolve_secret_key(
            "",
            app_env="development",
            secret_path=secret_path,
        )
        self.assertTrue(first.startswith("dev-local-"))
        self.assertEqual(first, second)
        self.assertEqual(secret_path.read_text(encoding="utf-8").strip(), first)

    def test_resolve_secret_key_keeps_production_without_fallback_file(self) -> None:
        """Valida que produção não cria arquivo de fallback quando o segredo não foi definido."""
        secret_path = self.base_path / "app_secret.key"
        resolved = _resolve_secret_key(
            "",
            app_env="production",
            secret_path=secret_path,
        )
        self.assertEqual(resolved, "")
        self.assertFalse(secret_path.exists())


if __name__ == "__main__":
    unittest.main()
