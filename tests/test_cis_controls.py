"""Verificações defensivas locais das salvaguardas do CIS Controls v8."""

import csv
from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def day(offset=0):
    return (datetime.now(UTC).date() + timedelta(days=offset)).isoformat()


def grant(**changes):
    return dict(name="Pessoa de Teste", department="Cadastro", ticket="QA-14", approved_by="gestor.qa",
                start=day(-10), stop=day(10), reviewed=day(), role="admin", unit_id=None) | changes


class CisControlsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_cis_policy_dates_and_assignment(self):
        from app.services.access_policy import authorized
        self.assertTrue(authorized(grant(), "teste", "admin", None))
        for wrong in (dict(start=day(1)), dict(stop=day()), dict(reviewed=day(1)), dict(reviewed=day(-90)),
                      dict(role="auditoria"), dict(unit_id=1), dict(name=" "), dict(ticket=""), dict(approved_by="TESTE")):
            self.assertFalse(authorized(grant(**wrong), "teste", "admin", None))
        self.assertFalse(authorized(grant(unit_id=True), "teste", "admin", 1))
        self.assertTrue(authorized(grant(role="recepcao", unit_id=3), "teste", "recepcao", 3))

    def test_cis_default_deny_missing_or_ambiguous_policy(self):
        from app.services import access_policy
        path = self.folder / "policy.json"
        with patch.object(access_policy, "APP_ENV", "production"), patch.dict(os.environ, APP_ACCESS_POLICY_FILE=""):
            self.assertFalse(access_policy.allowed("teste", "admin", None))
        with patch.dict(os.environ, APP_ACCESS_POLICY_FILE=str(path)):
            for text in ("[]", "{", '{"teste":{}, "teste":' + json.dumps(grant()) + "}", " " * 1048577):
                path.write_text(text, encoding="utf-8")
                self.assertFalse(access_policy.allowed("teste", "admin", None))

    def test_cis_grant_exact_format(self):
        from app.services.access_policy import authorized
        for wrong in (dict(reviewed=day().replace("-", "")), dict(additional=True)):
            self.assertFalse(authorized(grant(**wrong), "teste", "admin", None))

    def test_cis_rejects_duplicate_fields_in_reports(self):
        from scripts.review_findings import _read
        from scripts.review_inventory import _load
        path = self.folder / "controle.json"
        path.write_text('[{"severity":"high","severity":"low"}]', encoding="utf-8")
        self.assertRaises(ValueError, _read, path)
        path.write_text('{"assets":[],"assets":[{}]}', encoding="utf-8")
        with patch("scripts.review_inventory.review") as inspect:
            self.assertRaises(ValueError, _load, path)
            inspect.assert_not_called()

    def test_cis_idle_limit_mobile(self):
        from app import web
        with patch.object(web, "SESSION_IDLE_MINUTES", 15), patch.dict(os.environ, APP_TERMINAL_PROFILE="mobile"):
            self.assertRaisesRegex(RuntimeError, "SESSION_IDLE_MINUTES", web._validate_production)
        with patch.dict(os.environ, APP_TERMINAL_PROFILE="incorreto"):
            self.assertRaisesRegex(RuntimeError, "APP_TERMINAL_PROFILE", web._validate_production)

    def test_cis_connector_refused_before_import(self):
        from app.services import biometric
        with patch("app.config.APP_ENV", "production"), patch.dict(os.environ, APP_BIOMETRIC_PROVIDER_SHA256=""), \
                patch.object(biometric.importlib, "import_module") as importer:
            self.assertRaises(RuntimeError, biometric.resolve_biometric_provider, "plugin_qa:Reader")
            importer.assert_not_called()

    def test_cis_connector_approved_bytes(self):
        import sys
        from app.services.biometric import resolve_biometric_provider
        provider = self.folder / "pc_connector_qa.py"
        provider.write_text('class Reader:\n    provider_name = "qa"\n    def enroll(self, a): pass\n'
                            '    def verify(self, a, b): pass\n', encoding="utf-8")
        digest = hashlib.sha256(provider.read_bytes()).hexdigest()
        self.addCleanup(sys.modules.pop, "pc_connector_qa", None)
        with patch("app.config.APP_ENV", "production"), patch.dict(os.environ, APP_BIOMETRIC_PROVIDER_SHA256=digest), \
                patch.object(sys, "path", [str(self.folder), *sys.path]):
            self.assertEqual(resolve_biometric_provider("pc_connector_qa:Reader").provider_name, "qa")
            provider.write_text("# revisão não aprovada", encoding="utf-8")
            self.assertRaises(RuntimeError, resolve_biometric_provider, "pc_connector_qa:Reader")

    def test_cis_inventory_detects_drift_without_paths(self):
        from app.services.software_inventory import inventory
        report = inventory(ROOT / "requirements.lock")
        self.assertFalse(report["divergencias"])
        self.assertGreaterEqual(len(report["pacotes"]), 20)
        with patch("app.services.software_inventory.metadata.version", return_value="0"):
            report = inventory(ROOT / "requirements.lock")
        self.assertEqual(len(report["divergencias"]), len(report["pacotes"]))
        self.assertNotIn(str(ROOT), json.dumps(report))

    def test_cis_asset_and_service_review(self):
        from scripts.review_inventory import review
        asset = dict(id="app", hostname="local", address="127.0.0.1", hardware="virtual", owner="qa",
                     department="qa", authorized=True, reviewed=day())
        program = dict(asset="app", title="fixture", vendor="qa", version="1", installed=day(-10), purpose="teste",
                       authorized=True, supported_until=day(7), reviewed=day())
        account = dict(asset="app", account="conta-tecnica", department="qa", purpose="teste", reviewed=day(), authorized=True)
        data = dict(assets=[asset], software=[program], services=[account])
        self.assertEqual(review(data)["pendencias"], 0)
        program["supported_until"] = day(-1)
        account["reviewed"] = day(-90)
        self.assertEqual(review(data)["pendencias"], 2)
        program.update(exception="QA-1", mitigation="isolamento", accepted_by="qa", exception_until=day(7))
        self.assertEqual(review(data)["pendencias"], 1)
        self.assertNotIn("conta-tecnica", json.dumps(review(data)))
        account["asset"] = "desconhecido"
        self.assertRaises(ValueError, review, data)
        self.assertRaises(ValueError, review, dict(assets=[], software=[], services=[]))

    def test_cis_runtime_preflight(self):
        from app import web
        with patch.object(web, "APP_ENV", "production"), patch.dict(os.environ, APP_ACCESS_POLICY_FILE=""), \
                patch.object(web, "_validate_runtime_environment"), patch.object(web, "PresencaClinicaWebApp") as app:
            self.assertRaisesRegex(RuntimeError, "APP_ACCESS_POLICY_FILE", web.create_wsgi_application)
            app.assert_not_called()

    def test_cis_backup_key_is_not_web_credential(self):
        from app import web
        with patch.dict(os.environ, {"APP_BACKUP_KEY": "somente-da-rotina"}, clear=True), patch.object(web, "require_restricted_database") as db:
            self.assertRaisesRegex(RuntimeError, "administrativas", web.PresencaClinicaWebApp._start_restricted, unittest.mock.Mock())
            db.assert_not_called()

    def test_cis_release_criteria_and_retest(self):
        from scripts.review_findings import summarize
        now = datetime.now(UTC).replace(microsecond=0)
        start = now - timedelta(days=8)
        issue = dict(id="QA-1", asset="app", owner="equipe", severity="high", reported=start.isoformat())
        report = summarize([issue], now)
        self.assertEqual((report["vencidos"], report["bloqueiam"], report["abertos"]), (1, 1, 1))
        self.assertNotIn("equipe", json.dumps(report))
        self.assertRaises(ValueError, summarize, [issue, issue], now)
        issue.update(triaged=(start + timedelta(hours=2)).isoformat(), fixed=(start + timedelta(days=2)).isoformat(),
                     verified=now.isoformat())
        self.assertRaises(ValueError, summarize, [issue], now)
        issue.update(version="1.1.0", cause="controle-ausente", evidence="QA-11")
        report = summarize([issue], now)
        self.assertEqual((report["abertos"], report["bloqueiam"], report["corrigidos"]), (0, 0, 1))
        self.assertEqual(report["media_horas_correcao"], 48)
        issue["verified"] = start.isoformat()
        self.assertRaises(ValueError, summarize, [issue], now)

    def test_cis_release_rejects_invalid_timeline(self):
        from scripts.review_findings import summarize
        now = datetime.now(UTC)
        issue = dict(id="QA-1", asset="app", owner="qa", severity="high", reported=now.isoformat())
        for bad in (dict(severity="unknown"), dict(reported=day()), dict(reported=(now + timedelta(days=1)).isoformat()),
                    dict(token="proibido"), dict(verified=now.isoformat())):
            self.assertRaises(ValueError, summarize, [issue | bad], now)

    def test_cis_schedule_and_container(self):
        service = (ROOT / "scripts/systemd/presenca-backup.service").read_text(encoding="utf-8")
        timer = (ROOT / "scripts/systemd/presenca-backup.timer").read_text(encoding="utf-8")
        for token in ("UMask=0077", "NoNewPrivileges=true", "-m scripts.recovery_set backup", "ProtectSystem=strict"):
            self.assertIn(token, service)
        self.assertIn("OnCalendar=daily", timer)
        docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertNotIn("install -y --no-install-recommends curl", docker)
        self.assertIn("scripts/review_inventory.py", docker)
        prepare = (ROOT / "docker-compose.yml").read_text(encoding="utf-8").split("  prepare:\n")[1].split("\n  app:")[0]
        for key in ("read_only: true", "cap_drop: [ALL]", "no-new-privileges:true"):
            self.assertIn(key, prepare)

    def test_cis_history_preserved(self):
        with (ROOT / "docs/matriz-cis-v8.csv").open(encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        reviewed = [row for row in rows if row["Situação antes da revisão CIS"] == "Parcial"]
        expected = ("1.1 2.1 2.2 2.4 2.6 2.7 3.1 3.2 3.3 3.5 3.10 3.11 3.12 3.14 4.1 4.3 4.6 4.8 "
                    "5.1 5.2 5.5 5.6 6.1 6.2 6.6 6.7 7.1 7.2 7.4 7.7 8.1 8.7 11.1 11.2 11.5 12.2 12.4 13.10 "
                    "16.1 16.2 16.3 16.5 16.7 16.8 17.3 17.4 17.9 18.4")
        self.assertEqual([row["CIS v8"] for row in reviewed], expected.split())
        report = (ROOT / "docs/revisao-cis-v8.md").read_text(encoding="utf-8")
        for row in reviewed:
            self.assertIn(f'| {row["CIS v8"]} | {row["Situação"]} |', report)
        self.assertTrue(all(row["Situação"] == row["Situação antes da revisão CIS"] for row in rows if row not in reviewed))
