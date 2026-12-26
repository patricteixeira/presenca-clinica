"""Contrato de transporte dos comandos de recuperação."""

import os
import unittest
from pathlib import Path
from unittest.mock import patch


class DatabaseTransferTests(unittest.TestCase):
    def test_tls_propagates_without_inherited_secrets(self) -> None:
        from scripts.postgres_transfer import connection_environment
        url = "postgresql://operador@banco:5433/exemplo?sslmode=verify-full&sslrootcert=%2Fca.pem"
        url += "&sslcertmode=require&gssencmode=disable&sslcert=/cert.pem&sslkey=/key.pem"
        with patch.dict(os.environ, APP_SECRET_KEY="reservado", PGHOSTADDR="invalido", PGSSLMODE="disable"):
            env = connection_environment(url, "production")
        self.assertEqual(env["PGSSLMODE"], "verify-full")
        self.assertEqual(env["PGSSLROOTCERT"], "/ca.pem")
        self.assertEqual(env["PGPORT"], "5433")
        self.assertNotIn("PGPASSWORD", env)
        self.assertNotIn("APP_SECRET_KEY", env)
        self.assertNotIn("PGHOSTADDR", env)

    def test_rejects_unverified_or_ambiguous_destination(self) -> None:
        from scripts.postgres_transfer import connection_environment
        url = "postgresql://operador@localhost/exemplo"
        self.assertEqual(connection_environment(url, "test")["PGDATABASE"], "exemplo")
        self.assertRaises(ValueError, connection_environment, url, "production")
        self.assertRaises(ValueError, connection_environment, url.replace("localhost", "servidor"), "development")
        for query in ("?sslmode=prefer&sslmode=verify-full", "?sslmode=disable", "?outro=1", "/invalido", "#parte"):
            self.assertRaises(ValueError, connection_environment, url + query, "production")

    def test_launchers_use_same_transfer_policy(self) -> None:
        path = Path(__file__).resolve().parents[1] / "scripts"
        for file in ("backup_postgres.ps1", "restore_postgres.ps1", "backup_postgres.sh", "restore_postgres.sh"):
            script = (path / file).read_text(encoding="utf-8")
            self.assertIn("postgres_transfer.py", script)
            self.assertNotIn("eval ", script)

    def test_restore_refuses_used_destination(self) -> None:
        from scripts.postgres_transfer import restore
        with patch("scripts.postgres_transfer.run_tool", return_value="1") as tool:
            self.assertRaises(RuntimeError, restore, Path(__file__), {"PGDATABASE": "ocupado"}, False)
        self.assertEqual(tool.call_count, 1)
