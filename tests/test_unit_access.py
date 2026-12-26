"""Testes de controle de acesso horizontal por unidade de atendimento (A-08)."""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from app.models import User
from app.services.auth_common import (
    ROLE_ADMIN,
    ROLE_AUDITORIA,
    ROLE_RECEPCAO,
    UNASSIGNED_UNIT_SENTINEL,
    can_access_patient,
)
from app.services.auth_service import AuthService
from app.services.biometric import MockBiometricProvider
from app.services.patient_service import PatientService
from app.web_support import viewer_unit_id
from tests.postgres_helpers import drop_test_schema, require_postgres_url


def _make_user(
    *,
    role: str = ROLE_RECEPCAO,
    unit_id: int | None = None,
) -> User:
    """Cria um User sintético para testes da função can_access_patient."""
    return User(
        id=1,
        username="teste",
        role=role,
        is_active=True,
        created_at=None,
        updated_at=None,
        unit_id=unit_id,
    )


class CanAccessPatientLogicTests(unittest.TestCase):
    """Valida a lógica pura de can_access_patient sem banco de dados."""

    def test_admin_always_has_access(self) -> None:
        """A-08: administrador acessa paciente de qualquer unidade."""
        admin = _make_user(role=ROLE_ADMIN, unit_id=99)
        self.assertTrue(can_access_patient(admin, patient_unit_id=1))
        self.assertTrue(can_access_patient(admin, patient_unit_id=None))
        self.assertTrue(can_access_patient(admin, patient_unit_id=999))

    def test_user_without_unit_accesses_only_unitless_patients(self) -> None:
        """A-08: não-admin sem unidade acessa APENAS pacientes sem unidade.

        Um usuário de
        recepção criado sem unidade desligava silenciosamente o isolamento
        horizontal. Visão global agora é exclusiva do papel admin.
        """
        user = _make_user(role=ROLE_RECEPCAO, unit_id=None)
        self.assertFalse(can_access_patient(user, patient_unit_id=1))
        self.assertFalse(can_access_patient(user, patient_unit_id=99))
        self.assertTrue(can_access_patient(user, patient_unit_id=None))

    def test_assigned_user_cannot_access_unitless_patient(self) -> None:
        """A-08: um cadastro sem unidade não deve aparecer em outras unidades."""
        user = _make_user(role=ROLE_RECEPCAO, unit_id=5)
        self.assertFalse(can_access_patient(user, patient_unit_id=None))

    def test_user_with_unit_can_access_same_unit_patient(self) -> None:
        """A-08: usuário da unidade X acessa paciente da unidade X."""
        user = _make_user(role=ROLE_RECEPCAO, unit_id=3)
        self.assertTrue(can_access_patient(user, patient_unit_id=3))

    def test_user_with_unit_cannot_access_different_unit_patient(self) -> None:
        """A-08: usuário da unidade A não acessa paciente da unidade B."""
        user = _make_user(role=ROLE_RECEPCAO, unit_id=1)
        self.assertFalse(can_access_patient(user, patient_unit_id=2))

    def test_auditoria_role_obeys_unit_restriction(self) -> None:
        """A-08: auditoria com unidade segue as mesmas regras de acesso horizontal."""
        auditor = _make_user(role=ROLE_AUDITORIA, unit_id=7)
        self.assertTrue(can_access_patient(auditor, patient_unit_id=7))
        self.assertFalse(can_access_patient(auditor, patient_unit_id=8))
        self.assertFalse(can_access_patient(auditor, patient_unit_id=None))


class ViewerUnitScopeTests(unittest.TestCase):
    """Valida o escopo de listagem derivado da sessão (web_support.viewer_unit_id)."""

    @staticmethod
    def _session_for(user: User):
        """Monta uma AuthenticatedSession mínima — viewer_unit_id só lê .user."""
        from app.services.auth_common import AuthenticatedSession

        return AuthenticatedSession(user=user, session=None, token="")  # type: ignore[arg-type]

    def test_admin_keeps_global_view(self) -> None:
        """A-08: admin (com ou sem unidade) mantém visão global (None = sem filtro)."""
        self.assertIsNone(viewer_unit_id(self._session_for(_make_user(role=ROLE_ADMIN))))
        self.assertIsNone(
            viewer_unit_id(self._session_for(_make_user(role=ROLE_ADMIN, unit_id=4)))
        )

    def test_unit_scoped_user_filters_by_own_unit(self) -> None:
        """A-08: não-admin com unidade filtra pela própria unidade."""
        session = self._session_for(_make_user(role=ROLE_RECEPCAO, unit_id=5))
        self.assertEqual(viewer_unit_id(session), 5)

    def test_unitless_non_admin_gets_restrictive_sentinel(self) -> None:
        """A-08: não-admin SEM unidade recebe o sentinel restritivo, não visão global.

        O filtro SQL converte o marcador -1 em NULL para incluir só cadastros sem unidade.
        """
        session = self._session_for(_make_user(role=ROLE_RECEPCAO, unit_id=None))
        self.assertEqual(viewer_unit_id(session), UNASSIGNED_UNIT_SENTINEL)
        auditor = self._session_for(_make_user(role=ROLE_AUDITORIA, unit_id=None))
        self.assertEqual(viewer_unit_id(auditor), UNASSIGNED_UNIT_SENTINEL)

    def test_missing_session_has_no_filter(self) -> None:
        """Sem sessão o filtro é None — as rotas privadas já exigem login antes."""
        self.assertIsNone(viewer_unit_id(None))


class UnitRepositoryTests(unittest.TestCase):
    """Valida o CRUD de unidades no banco de dados."""

    def setUp(self) -> None:
        require_postgres_url()
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        self.base_path = temp_root / f"unit_access_{self._testMethodName}"
        if self.base_path.exists():
            shutil.rmtree(self.base_path, ignore_errors=True)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.database_path = self.base_path / "test.db"
        # B-02: dropa schema residual de runs anteriores antes de (re)inicializar.
        drop_test_schema(self.database_path)
        self.auth_service = AuthService(
            database_path=self.database_path,
            secret_key="unit-test-secret",
            initialize_runtime=True,
        )
        self.auth_service.create_initial_admin(
            username="admin.root",
            password="SenhaAdministradorMuitoForte123",
        )

    def tearDown(self) -> None:
        drop_test_schema(self.database_path)
        shutil.rmtree(self.base_path, ignore_errors=True)

    def test_create_and_list_units(self) -> None:
        """A-08: cria e lista unidades de atendimento."""
        unit_a = self.auth_service.create_unit(name="Unidade A")
        unit_b = self.auth_service.create_unit(name="Unidade B")
        units = self.auth_service.list_units()
        names = [u.name for u in units]
        self.assertIn("Unidade A", names)
        self.assertIn("Unidade B", names)
        self.assertEqual(unit_a.id, self.auth_service.get_unit(unit_a.id).id)
        self.assertTrue(unit_b.is_active)

    def test_duplicate_unit_name_raises(self) -> None:
        """A-08: nomes de unidade são únicos."""
        self.auth_service.create_unit(name="Oncologia")
        with self.assertRaisesRegex(ValueError, "unidade"):
            self.auth_service.create_unit(name="Oncologia")

    def test_blank_unit_name_raises(self) -> None:
        """A-08: nome em branco é rejeitado."""
        with self.assertRaisesRegex(ValueError, "branco"):
            self.auth_service.create_unit(name="   ")

    def test_update_unit(self) -> None:
        """A-08: atualiza nome e status de uma unidade."""
        unit = self.auth_service.create_unit(name="Radioterapia")
        updated = self.auth_service.update_unit(unit.id, name="Radioterapia Norte", is_active=False)
        self.assertEqual(updated.name, "Radioterapia Norte")
        self.assertFalse(updated.is_active)

    def test_list_units_active_only(self) -> None:
        """A-08: filtragem de unidades ativas."""
        u1 = self.auth_service.create_unit(name="Ativa")
        u2 = self.auth_service.create_unit(name="Inativa")
        self.auth_service.update_unit(u2.id, name="Inativa", is_active=False)
        active = self.auth_service.list_units(active_only=True)
        active_ids = [u.id for u in active]
        self.assertIn(u1.id, active_ids)
        self.assertNotIn(u2.id, active_ids)

    def test_create_user_with_unit_id(self) -> None:
        """A-08: usuário criado com unit_id reflete o valor no modelo."""
        unit = self.auth_service.create_unit(name="Unidade Teste")
        user = self.auth_service.create_user(
            username="recepcao.norte",
            password="SenhaMuitoForte1234",
            role=ROLE_RECEPCAO,
            unit_id=unit.id,
        )
        self.assertEqual(user.unit_id, unit.id)

    def test_user_without_unit_has_none_unit_id(self) -> None:
        """A-08: usuário sem unidade explícita tem unit_id=None."""
        user = self.auth_service.create_user(
            username="recepcao.geral",
            password="SenhaMuitoForte1234",
            role=ROLE_RECEPCAO,
        )
        self.assertIsNone(user.unit_id)

    def test_update_user_unit(self) -> None:
        """A-08: atualiza a unidade de um usuário existente."""
        unit = self.auth_service.create_unit(name="Unidade Update")
        user = self.auth_service.create_user(
            username="recepcao.troca",
            password="SenhaMuitoForte1234",
            role=ROLE_RECEPCAO,
        )
        self.assertIsNone(user.unit_id)
        updated = self.auth_service.update_user(
            user.id,
            role=ROLE_RECEPCAO,
            is_active=True,
            unit_id=unit.id,
        )
        self.assertEqual(updated.unit_id, unit.id)

    def test_clear_user_unit(self) -> None:
        """A-08: remove a unidade de um usuário usando clear_unit=True."""
        unit = self.auth_service.create_unit(name="Unidade Limpar")
        user = self.auth_service.create_user(
            username="recepcao.clear",
            password="SenhaMuitoForte1234",
            role=ROLE_RECEPCAO,
            unit_id=unit.id,
        )
        self.assertEqual(user.unit_id, unit.id)
        cleared = self.auth_service.update_user(
            user.id,
            role=ROLE_RECEPCAO,
            is_active=True,
            clear_unit=True,
        )
        self.assertIsNone(cleared.unit_id)


class PatientUnitAccessTests(unittest.TestCase):
    """Valida o armazenamento e verificação de unit_id em pacientes."""

    def setUp(self) -> None:
        require_postgres_url()
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        self.base_path = temp_root / f"patient_unit_{self._testMethodName}"
        if self.base_path.exists():
            shutil.rmtree(self.base_path, ignore_errors=True)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.database_path = self.base_path / "test.db"
        self.exports_dir = self.base_path / "exports"
        self.provider = MockBiometricProvider()
        # B-02: dropa schema residual de runs anteriores antes de (re)inicializar.
        drop_test_schema(self.database_path)
        self.auth_service = AuthService(
            database_path=self.database_path,
            secret_key="patient-unit-secret",
            initialize_runtime=True,
        )
        self.auth_service.create_initial_admin(
            username="admin.root",
            password="SenhaAdministradorMuitoForte123",
        )
        self.patient_service = PatientService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
            initialize_runtime=True,
        )

    def tearDown(self) -> None:
        drop_test_schema(self.database_path)
        shutil.rmtree(self.base_path, ignore_errors=True)

    def test_patient_created_with_unit_id(self) -> None:
        """A-08: paciente criado com unit_id persiste corretamente."""
        unit = self.auth_service.create_unit(name="UTI")
        patient = self.patient_service.create_patient(
            full_name="Ana Unidade",
            document_id="CPF-UNIT-001",
            birth_date="1990-05-01",
            phone="31999999001",
            notes="",
            biometric_sample="sample-unit-001",
            unit_id=unit.id,
        )
        self.assertEqual(patient.unit_id, unit.id)
        reloaded = self.patient_service.get_patient(patient.id)
        self.assertEqual(reloaded.unit_id, unit.id)

    def test_patient_created_without_unit_has_none(self) -> None:
        """A-08: paciente sem unidade tem unit_id=None."""
        patient = self.patient_service.create_patient(
            full_name="Bruno Sem Unidade",
            document_id="CPF-NOUNIT-001",
            birth_date="1985-03-15",
            phone="31999999002",
            notes="",
            biometric_sample="sample-nounit-001",
        )
        self.assertIsNone(patient.unit_id)

    def test_update_patient_preserves_unit_with_flag(self) -> None:
        """A-08: preserve_unit=True mantém a unidade original na atualização."""
        unit = self.auth_service.create_unit(name="Centro Cirúrgico")
        patient = self.patient_service.create_patient(
            full_name="Carlos Unidade",
            document_id="CPF-UNIT-002",
            birth_date="1970-08-20",
            phone="31999999003",
            notes="",
            biometric_sample="sample-unit-002",
            unit_id=unit.id,
        )
        updated = self.patient_service.update_patient(
            patient.id,
            full_name="Carlos Unidade Atualizado",
            document_id="CPF-UNIT-002",
            birth_date="1970-08-20",
            phone="31999999003",
            notes="Nota nova",
            preserve_unit=True,
        )
        self.assertEqual(updated.unit_id, unit.id)

    def test_update_patient_changes_unit(self) -> None:
        """A-08: unit_id explícito na atualização sobrescreve a unidade."""
        unit_a = self.auth_service.create_unit(name="Bloco A")
        unit_b = self.auth_service.create_unit(name="Bloco B")
        patient = self.patient_service.create_patient(
            full_name="Diana Transferida",
            document_id="CPF-UNIT-003",
            birth_date="1995-11-10",
            phone="31999999004",
            notes="",
            biometric_sample="sample-unit-003",
            unit_id=unit_a.id,
        )
        self.assertEqual(patient.unit_id, unit_a.id)
        updated = self.patient_service.update_patient(
            patient.id,
            full_name="Diana Transferida",
            document_id="CPF-UNIT-003",
            birth_date="1995-11-10",
            phone="31999999004",
            notes="",
            unit_id=unit_b.id,
        )
        self.assertEqual(updated.unit_id, unit_b.id)

    def test_sentinel_scope_lists_only_unitless_patients(self) -> None:
        """A-08: o sentinel restringe listagem/contagem ao pool de pacientes sem unidade."""
        unit = self.auth_service.create_unit(name="Unidade Restrita")
        assigned = self.patient_service.create_patient(
            full_name="Paciente Com Unidade",
            document_id="CPF-SENT-001",
            birth_date="1980-01-01",
            phone="31999999010",
            notes="",
            biometric_sample="sample-sent-001",
            unit_id=unit.id,
        )
        unitless = self.patient_service.create_patient(
            full_name="Paciente Sem Unidade",
            document_id="CPF-SENT-002",
            birth_date="1981-02-02",
            phone="31999999011",
            notes="",
            biometric_sample="sample-sent-002",
        )

        self.assertEqual(self.patient_service.count_patients(viewer_unit_id=unit.id), 1)
        self.assertEqual(self.patient_service.count_patients_with_biometrics(viewer_unit_id=unit.id), 1)
        self.assertEqual(self.patient_service.list_patients(search="CPF-SENT-002", viewer_unit_id=unit.id), [])
        self.assertEqual(self.patient_service.list_patients(search="Sem Unidade", viewer_unit_id=unit.id), [])
        get_candidate = self.patient_service.get_attendance_candidate
        self.assertEqual(get_candidate(assigned.id, viewer_unit_id=unit.id).document_id, "CPF-SENT-001")
        self.assertIsNone(get_candidate(unitless.id, viewer_unit_id=unit.id))
        self.assertIsNone(get_candidate(assigned.id, viewer_unit_id=UNASSIGNED_UNIT_SENTINEL))
        patients = self.patient_service.list_patients(
            viewer_unit_id=UNASSIGNED_UNIT_SENTINEL
        )
        self.assertEqual([patient.id for patient in patients], [unitless.id])
        self.assertEqual(
            self.patient_service.count_patients(viewer_unit_id=UNASSIGNED_UNIT_SENTINEL),
            1,
        )

    def test_can_access_patient_integration(self) -> None:
        """A-08: integração completa — recepcao da unidade A não acessa paciente da unidade B."""
        unit_a = self.auth_service.create_unit(name="Unidade Alfa")
        unit_b = self.auth_service.create_unit(name="Unidade Beta")
        patient_b = self.patient_service.create_patient(
            full_name="Eduardo Beta",
            document_id="CPF-BETA-001",
            birth_date="1988-07-04",
            phone="31999999005",
            notes="",
            biometric_sample="sample-beta-001",
            unit_id=unit_b.id,
        )
        user_a = _make_user(role=ROLE_RECEPCAO, unit_id=unit_a.id)
        user_b = _make_user(role=ROLE_RECEPCAO, unit_id=unit_b.id)
        admin = _make_user(role=ROLE_ADMIN)

        self.assertFalse(can_access_patient(user_a, patient_b.unit_id))
        self.assertTrue(can_access_patient(user_b, patient_b.unit_id))
        self.assertTrue(can_access_patient(admin, patient_b.unit_id))


if __name__ == "__main__":
    unittest.main()
