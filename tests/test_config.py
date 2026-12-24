from __future__ import annotations

import os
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

    def test_database_requires_own_connection(self) -> None:
        """Uma variável de outro projeto jamais seleciona o banco principal."""
        with patch.dict(os.environ, {"APP_DATABASE_URL": "postgresql://example.invalid/outro"}, clear=True):
            self.assertRaisesRegex(RuntimeError, "PRESENCA_DATABASE_URL", database._resolve_target)
        url = "postgresql://example.invalid/presenca_clinica"
        with patch.dict(os.environ, {"PRESENCA_DATABASE_URL": url}, clear=True):
            self.assertEqual(database._resolve_target().url, url)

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
