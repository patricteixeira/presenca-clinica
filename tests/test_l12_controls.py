"""Contratos de entrega e segurança verificáveis sem equipamento físico."""

from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class LocalControlTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_l12_dpapi_size_and_missing_pointer(self):
        from app.services.data_protection import DataProtector, DataProtectionError, _DataBlob
        self.assertRaises(DataProtectionError, DataProtector._blob_from_bytes, bytes(1048577))
        with patch("app.services.data_protection.string_at", side_effect=AssertionError):
            self.assertRaises(DataProtectionError, DataProtector._bytes_from_blob, _DataBlob(1, None))

    def test_l12_dpapi_output_released_on_error(self):
        from app.services import data_protection as dp
        blob, buffer = dp.DataProtector._blob_from_bytes(b"temporario")
        with patch.object(dp, "windll") as dll, patch.object(dp.DataProtector, "_bytes_from_blob", side_effect=ValueError):
            self.assertRaises(ValueError, dp.DataProtector._consume_blob, blob)
        dll.kernel32.LocalFree.assert_called_once()
        self.assertFalse(blob.pbData)
        self.assertEqual(blob.cbData, 0)
        self.assertEqual(buffer.raw, bytes(len(buffer.raw)))

    def test_l12_inputs_outside_source(self):
        from app.config import configured_key
        from app.services.auth_security import load_password_denylist
        key = self.folder / "key"
        key.write_text(secrets.token_hex(32), encoding="ascii")
        key.chmod(0o600)
        path, info = self._bundle()
        path.with_suffix(".json").write_text(json.dumps(info), encoding="ascii")
        with patch("app.config.BASE_DIR", self.folder):
            self.assertRaises(RuntimeError, configured_key, "", str(key))
            self.assertRaises(RuntimeError, load_password_denylist, str(path), required=True)

    def test_l12_runtime_grants(self):
        sql = (ROOT / "scripts/grant_runtime.sql").read_text(encoding="utf-8")
        self.assertIn("REVOKE DELETE, UPDATE ON attendance_records", sql)
        self.assertIn("GRANT UPDATE (notes, exported_file) ON attendance_records", sql)
        self.assertIn("REVOKE UPDATE ON audit_chain_state", sql)

    def test_l12_secret_file(self):
        from app.config import configured_key
        path = self.folder / "mounted"
        key = secrets.token_hex(32)
        path.write_text(key + "\n", encoding="ascii")
        path.chmod(0o600)
        self.assertEqual(configured_key("", str(path)), key)
        self.assertRaises(RuntimeError, configured_key, key, str(path))
        self.assertRaises(RuntimeError, configured_key, "", "relativa")
        if os.name == "posix":
            path.chmod(0o644)
            self.assertRaises(RuntimeError, configured_key, "", str(path))
            path.chmod(0o600)
        path.write_bytes(bytes(4097))
        self.assertRaises(RuntimeError, configured_key, "", str(path))

    def test_l12_key_policy_and_proxy(self):
        from app import web
        for invalid in ("a" * 64, "ab" * 32, "z" * 64, secrets.token_hex(16)):
            with patch.object(web, "APP_SECRET_KEY", invalid):
                self.assertRaisesRegex(RuntimeError, "APP_SECRET_KEY", web._validate_production)
        with patch.object(web, "APP_TRUST_PROXY_HEADERS", True):
            self.assertRaisesRegex(RuntimeError, "APP_TRUST_PROXY_HEADERS", web._validate_production)

    def _bundle(self):
        path = self.folder / "list"
        info = dict(min_length=12, max_length=128, issued=datetime.now(UTC).date().isoformat())
        for label, suffix, count in (("common", "", 3000), ("breached", ".breached", 4)):
            payload = "\n".join(hashlib.sha256(f"fixture-{label}-{i}".encode()).hexdigest() for i in range(count))
            Path(str(path) + suffix).write_bytes(payload.encode())
            info[label] = dict(source="teste", sha256=hashlib.sha256(payload.encode()).hexdigest())
        return path, info

    def test_l12_lists_expire_and_reject_wrong_policy(self):
        from app.services.auth_security import load_password_denylist
        path, info = self._bundle()
        self.assertRaises(RuntimeError, load_password_denylist, str(path), required=True)
        for change in (dict(min_length=10), dict(issued="2001-01-01"), dict(issued="2999-10-01"), dict(breached={})):
            path.with_suffix(".json").write_text(json.dumps(info | change), encoding="ascii")
            self.assertRaises(RuntimeError, load_password_denylist, str(path), required=True)

    def test_l12_lists_pin_and_apply_each_source(self):
        from app.services.auth_security import load_password_denylist, validate_new_password
        path, info = self._bundle()
        path.with_suffix(".json").write_text(json.dumps(info), encoding="ascii")
        policy = load_password_denylist(str(path), required=True)
        for word in ("fixture-common-22", "fixture-breached-3"):
            self.assertRaises(ValueError, validate_new_password, word, "conta", policy)
        validate_new_password("Uma frase aleatória de teste", "conta", policy)
        with patch("app.services.auth_security._today", return_value=datetime.now(UTC).date() + timedelta(days=91)):
            self.assertRaises(RuntimeError, validate_new_password, "Uma frase aleatória de teste", "conta", policy)
        path.with_suffix(".breached").write_bytes(hashlib.sha256(b"outra").hexdigest().encode())
        self.assertRaises(RuntimeError, load_password_denylist, str(path), required=True)

    def test_l12_service_rejects_password_challenges(self):
        from app import database
        from scripts.postgres_transfer import connection_environment
        url = ("postgresql://web@db/base?sslmode=verify-full&sslcertmode=require&gssencmode=disable"
               "&sslrootcert=/ca&sslcert=/c&sslkey=/k")
        with patch.object(database, "ConnectionPool") as pool, patch.object(database, "APP_ENV", "production"):
            with patch.dict(database._POOLS, clear=True):
                database._open_or_reuse_pool(url)
            self.assertEqual(pool.call_args.kwargs["kwargs"].get("require_auth"), "none")
        self.assertEqual(connection_environment(url, "production").get("PGREQUIREAUTH"), "none")

    def test_l12_no_static_database_credentials(self):
        from app.database import validate_production_dsn
        from scripts.postgres_transfer import connection_environment
        suffix = "@db/base?sslmode=verify-full&sslcertmode=require&gssencmode=disable&sslrootcert=/ca&sslcert=/c&sslkey=/k"
        for account in ("root", "postgres", "admin", "web:" + secrets.token_hex(16)):
            url = "postgresql://" + account + suffix
            self.assertRaises(RuntimeError, validate_production_dsn, url)
            self.assertRaises(ValueError, connection_environment, url, "production")
        for option in ("password", "passfile", "service", "options"):
            self.assertRaises(RuntimeError, validate_production_dsn, "postgresql://web" + suffix + "&" + option + "=x")

    def test_l12_package_inventory_and_schedule(self):
        pipeline = (ROOT / ".github/workflows/python-app.yml").read_text("utf-8")
        self.assertIn("schedule:", pipeline)
        self.assertIn("pip_audit -r requirements.lock", pipeline)
        pins = [line for line in (ROOT / "requirements.lock").read_text().splitlines() if line and line[0] != "#"]
        packages = (ROOT / "requirements-hashes.lock").read_text().splitlines()
        self.assertCountEqual([line.split()[0] for line in packages], pins)
        for line in packages:
            self.assertRegex(line, r"^\S+==\S+( --hash=sha256:[a-f0-9]{64})+$")

    def test_l12_historical_scope(self):
        import csv
        with (ROOT / "docs/matriz-asvs-5.csv").open(encoding="utf-8-sig") as stream:
            rows = [r for r in csv.DictReader(stream) if r["Situação antes da revisão L1/L2"] == "Parcial"]
        ids = ("1.4.1 1.4.3 2.3.3 4.1.3 6.2.4 6.2.12 6.4.3 6.4.4 11.2.3 11.6.1 12.3.2 13.2.1 13.2.2 13.2.3 "
               "13.3.1 13.3.2 13.4.5 14.2.2 14.2.4 14.3.1 15.2.1 16.2.4 16.4.2 16.5.2")
        self.assertCountEqual([r["ASVS 5.0.0"] for r in rows], ["V" + i for i in ids.split()])
        report = (ROOT / "docs/revisao-controles-l1-l2.md").read_text("utf-8")
        for item in rows:
            self.assertIn(f'| {item["ASVS 5.0.0"]} | {item["Situação"]} |', report)
