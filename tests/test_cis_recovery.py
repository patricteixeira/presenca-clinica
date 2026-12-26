"""Contrato das cópias com dados sintéticos e falhas controladas."""

from contextlib import nullcontext
import io
import os
from pathlib import Path
import secrets
import tempfile
import unittest
from unittest.mock import Mock, patch


class CisRecoveryTests(unittest.TestCase):
    def setUp(self):
        from scripts import recovery_set as recovery
        from app.services.data_protection import DataProtector
        self.recovery = recovery
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.volume = root / "volume"
        self.archive = root / "backups"
        self.restored = root / "restored"
        self.archive.mkdir()
        self.file = self.volume / "2026-10-01" / "presenca_00000001.brec"
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(DataProtector().encrypt_file_payload(b"comprovante sintetico", purpose="receipt.content"))
        self.key = secrets.token_bytes(32)
        self.env = {"PGDATABASE": "origem"}
        self.db = Mock()
        self.db.execute.return_value = [(1,)]

    def _create(self):
        with patch.object(self.recovery, "_freeze", return_value=nullcontext(self.db)), \
                patch.object(self.recovery, "_dump", return_value=nullcontext(io.BytesIO(b"conteudo reservado" * 9000))):
            return self.recovery.backup_set(self.archive, self.volume, self.env, self.key)

    def test_cis_backup_checks_attendance_ids_before_publication(self):
        for expected in ([(2,)], [(1,), (2,)], []):
            self.db.execute.return_value = expected
            self.assertRaises(ValueError, self._create)
        self.db.execute.return_value = [(1,)]
        extra = self.volume / "2026-10-02" / self.file.name
        extra.parent.mkdir()
        extra.write_bytes(self.file.read_bytes())
        self.assertRaises(ValueError, self._create)
        self.assertFalse(list(self.archive.glob("backup-*")))

    def test_cis_backup_key_is_dedicated(self):
        key = self.key.hex()
        for env in ({"APP_BACKUP_KEY": "ab" * 32}, {"APP_BACKUP_KEY": key, "APP_SECRET_KEY": secrets.token_hex(32)},
                    {"APP_BACKUP_KEY": key, "APP_SECRET_KEY_FILE": "apenas-web"}):
            self._reject_mixed_credentials(env)

    def _reject_mixed_credentials(self, env):
        with patch.dict(os.environ, env, clear=True), patch.object(self.recovery, "verify_set") as verify:
            self.assertRaises(ValueError, self.recovery._execute, Mock(action="verify", path=self.archive))
            verify.assert_not_called()

    def test_cis_backup_encrypted_and_authenticated(self):
        package = self._create()
        self.assertNotIn(b"conteudo reservado", (package / "database.enc").read_bytes())
        self.assertEqual(self.recovery.verify_set(package, self.key)["receipts"], 1)
        self.assertRaises(ValueError, self.recovery.verify_set, package, secrets.token_bytes(32))
        encrypted = package / "database.enc"
        encrypted.write_bytes(encrypted.read_bytes()[:-1])
        self.assertRaises(ValueError, self.recovery.verify_set, package, self.key)

    def test_cis_manifest_protected(self):
        package = self._create()
        manifest = package / "manifest.json"
        manifest.write_bytes(manifest.read_bytes() + b" ")
        self.assertRaises(ValueError, self.recovery.verify_set, package, self.key)

    def test_cis_restore_validates_before_database(self):
        package = self._create()
        receipt = next(package.rglob("*.brec"))
        receipt.write_bytes(receipt.read_bytes() + b"x")
        with patch.object(self.recovery, "_restore_database") as action:
            self.assertRaises(ValueError, self.recovery.restore_set, package, self.restored, {"PGDATABASE": "outra"}, self.key)
            action.assert_not_called()
        self.assertFalse(self.restored.exists())

    def test_cis_refuses_extra_or_missing_files(self):
        package = self._create()
        extra = package / "extra"
        extra.write_bytes(b"teste")
        self.assertRaises(ValueError, self.recovery.verify_set, package, self.key)
        extra.unlink()
        next(package.rglob("*.brec")).unlink()
        self.assertRaises(ValueError, self.recovery.verify_set, package, self.key)

    def test_cis_refuses_plain_pending_or_overlapping(self):
        self.file.with_suffix(".brec.pending-delete").write_bytes(b"pendente")
        self.assertRaises(ValueError, self._create)
        self.file.with_suffix(".brec.pending-delete").unlink()
        self.file.write_bytes(b"texto")
        self.assertRaises(ValueError, self._create)
        self.archive = self.volume
        self.assertRaises(ValueError, self._create)

    def test_cis_dump_failure_not_published(self):
        with patch.object(self.recovery, "_freeze", return_value=nullcontext(self.db)), \
                patch.object(self.recovery, "_dump", side_effect=OSError):
            self.assertRaises(OSError, self.recovery.backup_set, self.archive, self.volume, self.env, self.key)
        self.assertFalse(list(self.archive.glob("backup-*")))

    def test_cis_restore_protects_source_and_existing_volume(self):
        package = self._create()
        with patch.object(self.recovery, "_restore_database") as action:
            self.assertRaises(ValueError, self.recovery.restore_set, package, self.restored, self.env, self.key)
            self.assertRaises(ValueError, self.recovery.restore_set, package, self.volume, {"PGDATABASE": "outra"}, self.key)
            action.assert_not_called()

    def test_cis_recovery_roundtrip(self):
        package = self._create()
        captured = []
        with patch.object(self.recovery, "_restore_database", side_effect=lambda env, data: captured.append(data.read())):
            self.recovery.restore_set(package, self.restored, {"PGDATABASE": "outra"}, self.key)
        self.assertEqual(captured, [b"conteudo reservado" * 9000])
        self.assertEqual((self.restored / self.file.relative_to(self.volume)).read_bytes(), self.file.read_bytes())
