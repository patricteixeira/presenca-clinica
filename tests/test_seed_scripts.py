"""Testes dos scripts de seed de demonstração (guard contra uso em produção).

Os seeds criam pacientes/atendimentos FICTÍCIOS. Rodá-los por engano contra o
banco de produção contaminaria o acervo de forma permanente — a trilha de
auditoria com hash encadeado impede apagar sem rastro. O guard exige a
variável APP_ALLOW_DEMO_SEED=true para semear em produção.
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from scripts.seed_common import ensure_demo_seed_allowed


class DemoSeedGuardTests(unittest.TestCase):
    """Valida a lógica pura do guard de semeadura."""

    def test_allows_seeding_outside_production(self) -> None:
        """Em development/test o seed roda sem exigir flag."""
        ensure_demo_seed_allowed(app_env="development", allow_flag="")
        ensure_demo_seed_allowed(app_env="test", allow_flag="")

    def test_rejects_seeding_in_production_without_flag(self) -> None:
        """Produção sem a flag explícita recusa, citando a variável de override."""
        with self.assertRaisesRegex(RuntimeError, "APP_ALLOW_DEMO_SEED"):
            ensure_demo_seed_allowed(app_env="production", allow_flag="")

    def test_allows_seeding_in_production_with_explicit_flag(self) -> None:
        """APP_ALLOW_DEMO_SEED=true libera a demo institucional consciente."""
        ensure_demo_seed_allowed(app_env="production", allow_flag="true")

    def test_flag_variants_are_normalized(self) -> None:
        """Valores booleanos usuais funcionam; qualquer outro valor recusa."""
        ensure_demo_seed_allowed(app_env="production", allow_flag=" TRUE ")
        ensure_demo_seed_allowed(app_env="production", allow_flag="1")
        with self.assertRaises(RuntimeError):
            ensure_demo_seed_allowed(app_env="production", allow_flag="false")
        with self.assertRaises(RuntimeError):
            ensure_demo_seed_allowed(app_env="production", allow_flag="talvez")


class SeedScriptsUseGuardTests(unittest.TestCase):
    """Valida que os scripts consultam o guard ANTES de tocar o banco."""

    def test_patient_examples_use_synthetic_contact_details(self) -> None:
        """Os exemplos não contêm endereços nem telefones utilizáveis."""
        from scripts.seed_demo_patients import _demo_patient_payload

        patient = _demo_patient_payload(1, "Paciente de teste")
        self.assertTrue(str(patient["city"]).startswith("Cidade Exemplo"))
        self.assertTrue(str(patient["phone"]).startswith("(00)"))

    def test_seed_demo_patients_refuses_production_before_touching_database(self) -> None:
        """seed_demo_patients levanta em produção sem construir serviço algum."""
        from scripts import seed_demo_patients as script

        # O guard precisa disparar antes de PatientService(initialize_runtime=True);
        # se o serviço fosse construído, o teste tocaria o banco de PRESENCA_DATABASE_URL.
        with patch("scripts.seed_demo_patients.APP_ENV", "production"):
            with self.assertRaisesRegex(RuntimeError, "APP_ALLOW_DEMO_SEED"):
                script.seed_demo_patients()

    def test_seed_demo_attendance_refuses_production_before_touching_database(self) -> None:
        """seed_demo_attendance levanta em produção sem construir serviço algum."""
        from scripts import seed_demo_attendance as script

        with patch("scripts.seed_demo_attendance.APP_ENV", "production"):
            with self.assertRaisesRegex(RuntimeError, "APP_ALLOW_DEMO_SEED"):
                script.seed_demo_attendance()


if __name__ == "__main__":
    unittest.main()
