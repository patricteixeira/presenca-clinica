"""A carga sintética fica restrita a ambientes locais conhecidos."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from scripts.seed_common import ensure_demo_seed_allowed


class DemoSeedGuardTests(unittest.TestCase):
    """Valida a lógica pura do guard de semeadura."""

    def test_allows_seeding_outside_production(self) -> None:
        """Em development/test o seed roda sem exigir flag."""
        ensure_demo_seed_allowed(app_env="development")
        ensure_demo_seed_allowed(app_env="test")

    def test_rejects_seeding_in_production_without_flag(self) -> None:
        with self.assertRaises(RuntimeError):
            ensure_demo_seed_allowed(app_env="production")

    def test_rejects_unknown_environment(self) -> None:
        with self.assertRaises(RuntimeError):
            ensure_demo_seed_allowed(app_env="prodution")

    def test_no_override_for_production(self) -> None:
        from scripts import seed_demo_patients as script
        with patch.dict("os.environ", APP_ALLOW_DEMO_SEED="true"), patch.object(script, "APP_ENV", "production"), \
                patch.object(script, "PatientService") as service:
            self.assertRaises(RuntimeError, script.seed_demo_patients)
            service.assert_not_called()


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
            with self.assertRaisesRegex(RuntimeError, "APP_ENV"):
                script.seed_demo_patients()

    def test_seed_demo_attendance_refuses_production_before_touching_database(self) -> None:
        """seed_demo_attendance levanta em produção sem construir serviço algum."""
        from scripts import seed_demo_attendance as script

        with patch("scripts.seed_demo_attendance.APP_ENV", "production"):
            with self.assertRaisesRegex(RuntimeError, "APP_ENV"):
                script.seed_demo_attendance()


if __name__ == "__main__":
    unittest.main()
