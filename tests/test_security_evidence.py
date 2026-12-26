"""Consistência do escopo avaliado. Estes testes não certificam conformidade."""

import csv
import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


def _read_csv(name: str) -> list[dict[str, str]]:
    with (ROOT / "docs" / name).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class SecurityEvidenceTests(unittest.TestCase):
    def test_asvs_scope(self) -> None:
        rows = _read_csv("matriz-asvs-5.csv")
        self.assertEqual(len(rows), 345)
        self.assertEqual(len({row["ASVS 5.0.0"] for row in rows}), len(rows))
        scoped = [row for row in rows if row["Nível mínimo"] in ("L1", "L2")]
        self.assertEqual(len(scoped), 253)
        self.assertEqual(sum(row["Situação inicial"] == "Não avaliado" for row in scoped), 187)
        self._check_rows(scoped)

    def test_l3_evidence(self) -> None:
        rows = _read_csv("matriz-asvs-5.csv")
        scoped = [r for r in rows if r["Nível mínimo"] == "L3"]
        self.assertEqual(len(scoped), 92)
        self._check_rows(scoped)
        extra = {r["ASVS 5.0.0"].removeprefix("V") for r in rows if r["Exigência adicional L3"]}
        self.assertEqual(extra, {"3.4.3", "6.3.3", "6.6.1", "10.4.3", "12.1.2", "13.3.1", "16.3.2"})

    def test_l3_component_sources_and_inventory(self) -> None:
        from scripts.crypto_inventory import inventory
        results = inventory(ROOT / "app")
        self.assertTrue(any("cryptography" in item and "AESGCM" in item for item in results))
        self.assertTrue(any("pyotp" in item for item in results))
        self.assertIn("--isolated install --index-url https://pypi.org/simple", (ROOT / "Dockerfile").read_text("utf-8"))
        self.assertIn("scripts/review_retention.py", (ROOT / "Dockerfile").read_text("utf-8"))
        self.assertIn("no-new-privileges:true", (ROOT / "docker-compose.yml").read_text("utf-8"))

    def test_cis_scope(self) -> None:
        rows = _read_csv("matriz-cis-v8.csv")
        counts = (5, 7, 14, 12, 6, 8, 7, 12, 7, 7, 5, 8, 11, 9, 7, 14, 9, 5)
        ids = [f"{i}.{j}" for i, count in enumerate(counts, 1) for j in range(1, count + 1)]
        self.assertEqual([row["CIS v8"] for row in rows], ids)
        self._check_rows(rows)

    def _check_rows(self, rows) -> None:
        for row in rows:
            self.assertNotIn(None, row, "Há colunas extras. Confira as aspas dos campos com vírgulas.")
            self.assertIn(row["Situação"], ("Evidência local", "Parcial", "Não aplicável", "Externo", "Governança"))
            self.assertTrue(row["Evidência e limite"].strip())
            self.assertTrue(row["Próximo passo"].strip())

    @unittest.skipUnless((ROOT / ".git").exists(), "Cópia sem metadados Git")
    def test_delivery_contains_sql_but_excludes_private_files(self) -> None:
        # O teste de exclusões independe das opções temporárias de Git herdadas do executor.
        env = dict(os.environ, GIT_CONFIG_COUNT="0")
        for name in ("scripts/grant_runtime.sql", "scripts/init-demo.sql", ".env", "data/test.sql", "copia.sql"):
            code = subprocess.run(["git", "check-ignore", "--no-index", "-q", name], cwd=ROOT, env=env).returncode
            self.assertEqual(code, int(name.startswith("scripts/")), name)
