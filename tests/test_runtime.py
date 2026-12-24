from __future__ import annotations

import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

from app.services.attendance_service import AttendanceService
from app.services.audit_integrity import AuditIntegrityService
from app.services.audit_service import AuditService
from app.services.auth_lockout_repository import AuthLockoutRepository
from app.services.auth_service import AuthService
from app.services.biometric import (
    BiometricTemplate,
    BiometricVerification,
    MockBiometricProvider,
    resolve_biometric_provider,
)
from app.services.data_protection import DataProtector
from app.services.patient_lookup_index import PatientLookupIndex
from app.services.patient_service import PatientService
from app.services.rate_limiter import InMemoryRateLimiter
from app.web import PresencaClinicaWebApp
from app.database import database_schema_exists
from tests.postgres_helpers import drop_test_schema, require_postgres_url


class FakeHardwareBiometricProvider:
    """Provider mínimo usado pelos testes de injeção por configuração.

    Cumpre o Protocol BiometricProvider sem depender de hardware — serve de
    modelo para a implementação real que a instalação usará via
    APP_BIOMETRIC_PROVIDER.
    """

    provider_name = "fake-hardware"

    def enroll(self, sample: str) -> BiometricTemplate:
        """Matrícula fictícia apenas para satisfazer o contrato nos testes."""
        return BiometricTemplate(
            provider=self.provider_name,
            algorithm="none",
            iterations=0,
            salt="",
            digest=sample,
            enrolled_at="2026-01-01T00:00:00Z",
        )

    def verify(self, sample: str, template: BiometricTemplate) -> BiometricVerification:
        """Verificação fictícia apenas para satisfazer o contrato nos testes."""
        return BiometricVerification(
            matched=sample == template.digest,
            score=1.0,
            provider=self.provider_name,
        )


class IncompleteBiometricProvider:
    """Classe propositalmente SEM verify() para o teste de validação de contrato."""

    provider_name = "incompleto"

    def enroll(self, sample: str) -> None:
        """Presente apenas para o contrato ficar parcialmente satisfeito."""
        return None


class BiometricProviderResolutionTests(unittest.TestCase):
    """Valida a injeção do provider biométrico por configuração (APP_BIOMETRIC_PROVIDER).

    É o mecanismo que permite conectar o leitor real ajustando apenas
    configuração da aplicação.
    """

    FAKE_SPEC = "tests.test_runtime:FakeHardwareBiometricProvider"

    def test_empty_spec_resolves_to_mock_provider(self) -> None:
        """Sem configuração, o default permanece o provider simulado."""
        provider = resolve_biometric_provider("")
        self.assertIsInstance(provider, MockBiometricProvider)

    def test_dotted_spec_loads_and_instantiates_the_class(self) -> None:
        """Valida que 'modulo:Classe' importa, instancia e retorna o provider real.

        As asserções usam o nome da classe (não isinstance): sob 'unittest
        discover' este módulo é importado como 'test_runtime', enquanto o
        resolver importa 'tests.test_runtime' — objetos de classe distintos
        para a mesma classe.
        """
        provider = resolve_biometric_provider(self.FAKE_SPEC)
        self.assertEqual(type(provider).__name__, "FakeHardwareBiometricProvider")
        self.assertEqual(provider.provider_name, "fake-hardware")

    def test_spec_without_colon_is_rejected_with_format_hint(self) -> None:
        """Valida que o formato inválido falha cedo explicando o formato esperado."""
        with self.assertRaisesRegex(RuntimeError, "modulo:Classe"):
            resolve_biometric_provider("tests.test_runtime.FakeHardwareBiometricProvider")

    def test_unimportable_module_is_rejected_with_clear_error(self) -> None:
        """Valida que módulo inexistente falha com mensagem citando o spec configurado."""
        with self.assertRaisesRegex(RuntimeError, "pacote_inexistente"):
            resolve_biometric_provider("pacote_inexistente.leitor:Provider")

    def test_class_missing_contract_methods_is_rejected(self) -> None:
        """Valida que classe sem o contrato completo (enroll/verify/provider_name) é recusada."""
        with self.assertRaisesRegex(RuntimeError, "verify"):
            resolve_biometric_provider("tests.test_runtime:IncompleteBiometricProvider")

    def test_services_use_configured_provider_by_default(self) -> None:
        """Valida que os serviços constroem o provider configurado quando nenhum é injetado."""
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        database_path = temp_root / "provider_config" / "test.db"
        with patch("app.services.biometric.APP_BIOMETRIC_PROVIDER", self.FAKE_SPEC):
            patient_service = PatientService(database_path=database_path)
            attendance_service = AttendanceService(database_path=database_path)
        # Nome da classe em vez de isinstance: ver nota no teste do resolver.
        self.assertEqual(
            type(patient_service.biometric_provider).__name__,
            "FakeHardwareBiometricProvider",
        )
        self.assertEqual(
            type(attendance_service.biometric_provider).__name__,
            "FakeHardwareBiometricProvider",
        )


class RuntimeInitializationTests(unittest.TestCase):
    """Agrupa testes automatizados da inicialização explícita do ambiente de execução."""
    def setUp(self) -> None:
        """Prepara o ambiente isolado necessário para cada teste."""
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        self.base_path = temp_root / f"runtime_{self._testMethodName}"
        if self.base_path.exists():
            shutil.rmtree(self.base_path, ignore_errors=True)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.database_path = self.base_path / "test.db"
        self.exports_dir = self.base_path / "exports"
        self.provider = MockBiometricProvider()
        require_postgres_url()
        # B-02: dropa schema residual de runs anteriores antes de (re)inicializar.
        drop_test_schema(self.database_path)

    def tearDown(self) -> None:
        """Remove os artefatos temporários e dropa todos os schemas criados pelo teste (B-02)."""
        drop_test_schema(self.database_path)
        shutil.rmtree(self.base_path, ignore_errors=True)

    def test_service_constructors_do_not_create_runtime_artifacts_implicitly(self) -> None:
        """Valida que os construtores não criam artefatos de execução de forma implicita."""
        AuthService(
            database_path=self.database_path,
            secret_key="runtime-secret-key",
        )
        PatientService(
            database_path=self.database_path,
            biometric_provider=self.provider,
        )
        AttendanceService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
        )
        AuditService(
            database_path=self.database_path,
            secret_key="runtime-secret-key",
        )

        self.assertFalse(self.database_path.exists())
        self.assertFalse(self.exports_dir.exists())

    def test_mock_biometric_provider_is_rejected_in_production(self) -> None:
        """Recusa o provedor biométrico simulado em produção."""
        with patch("app.services.patient_service.APP_ENV", "production"):
            with self.assertRaisesRegex(RuntimeError, "MockBiometricProvider"):
                PatientService(
                    database_path=self.database_path,
                    exports_dir=self.exports_dir,
                    biometric_provider=self.provider,
                )

        with patch("app.services.attendance_service.APP_ENV", "production"):
            with self.assertRaisesRegex(RuntimeError, "MockBiometricProvider"):
                AttendanceService(
                    database_path=self.database_path,
                    exports_dir=self.exports_dir,
                    biometric_provider=self.provider,
                )

    def test_mock_biometric_allowed_in_production_with_override_flag(self) -> None:
        """Permite o provedor simulado em produção quando APP_ALLOW_MOCK_BIOMETRICS=true.

        Demonstrações institucionais conscientes podem optar pelo mock em produção;
        o default permanece bloqueando (ver teste de rejeição acima).
        """
        with patch("app.services.patient_service.APP_ENV", "production"), patch(
            "app.services.patient_service.APP_ALLOW_MOCK_BIOMETRICS", True
        ):
            service = PatientService(
                database_path=self.database_path,
                exports_dir=self.exports_dir,
                biometric_provider=self.provider,
            )
            self.assertIsInstance(service, PatientService)

        with patch("app.services.attendance_service.APP_ENV", "production"), patch(
            "app.services.attendance_service.APP_ALLOW_MOCK_BIOMETRICS", True
        ):
            service = AttendanceService(
                database_path=self.database_path,
                exports_dir=self.exports_dir,
                biometric_provider=self.provider,
            )
            self.assertIsInstance(service, AttendanceService)

    def test_initialize_runtime_creates_schema_and_runtime_paths_explicitly(self) -> None:
        """Valida que a inicialização explícita cria esquema e diretórios de execução."""
        auth_service = AuthService(
            database_path=self.database_path,
            secret_key="runtime-secret-key",
        )
        patient_service = PatientService(
            database_path=self.database_path,
            biometric_provider=self.provider,
        )
        attendance_service = AttendanceService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
        )
        audit_service = AuditService(
            database_path=self.database_path,
            secret_key="runtime-secret-key",
        )

        auth_service.initialize_runtime()
        patient_service.initialize_runtime()
        attendance_service.initialize_runtime()
        audit_service.initialize_runtime()

        self.assertTrue(database_schema_exists(self.database_path))
        self.assertTrue(self.exports_dir.exists())
        self.assertFalse(auth_service.has_users())

    def test_web_app_constructor_does_not_create_runtime_artifacts_implicitly(self) -> None:
        """Valida que o construtor da aplicação web não inicializa runtime por conta própria."""
        app = PresencaClinicaWebApp(
            patient_service=PatientService(
                database_path=self.database_path,
                exports_dir=self.exports_dir,
                biometric_provider=self.provider,
            ),
            attendance_service=AttendanceService(
                database_path=self.database_path,
                exports_dir=self.exports_dir,
                biometric_provider=self.provider,
            ),
            auth_service=AuthService(
                database_path=self.database_path,
                secret_key="runtime-secret-key",
            ),
            audit_service=AuditService(
                database_path=self.database_path,
                secret_key="runtime-secret-key",
            ),
        )

        self.assertIsInstance(app, PresencaClinicaWebApp)
        self.assertFalse(self.database_path.exists())
        self.assertFalse(self.exports_dir.exists())

    def test_web_app_initialize_runtime_creates_runtime_artifacts_explicitly(self) -> None:
        """Valida que a aplicação web só cria runtime depois da chamada explícita de inicialização."""
        app = PresencaClinicaWebApp(
            patient_service=PatientService(
                database_path=self.database_path,
                exports_dir=self.exports_dir,
                biometric_provider=self.provider,
            ),
            attendance_service=AttendanceService(
                database_path=self.database_path,
                exports_dir=self.exports_dir,
                biometric_provider=self.provider,
            ),
            auth_service=AuthService(
                database_path=self.database_path,
                secret_key="runtime-secret-key",
            ),
            audit_service=AuditService(
                database_path=self.database_path,
                secret_key="runtime-secret-key",
            ),
        )

        app.initialize_runtime()

        self.assertTrue(database_schema_exists(self.database_path))
        self.assertTrue(self.exports_dir.exists())
        self.assertFalse(app.auth_service.has_users())

    def test_web_app_refuses_startup_when_audit_secret_differs_from_baseline(self) -> None:
        """Valida que a aplicação não sobe quando a trilha de auditoria pertence a outro segredo."""
        auth_service = AuthService(
            database_path=self.database_path,
            secret_key="runtime-secret-key-a",
        )
        patient_service = PatientService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
        )
        attendance_service = AttendanceService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
        )
        seeded_audit_service = AuditService(
            database_path=self.database_path,
            secret_key="runtime-secret-key-a",
        )
        auth_service.initialize_runtime()
        seeded_audit_service.initialize_runtime()

        app = PresencaClinicaWebApp(
            patient_service=patient_service,
            attendance_service=attendance_service,
            auth_service=auth_service,
            audit_service=AuditService(
                database_path=self.database_path,
                secret_key="runtime-secret-key-b",
            ),
        )

        with self.assertRaisesRegex(RuntimeError, "outro segredo"):
            app.initialize_runtime()

    def test_components_refuse_construction_when_secret_key_is_empty(self) -> None:
        """C-04: cada componente cripto/segurança recusa secret_key vazia em vez de cair em pepper estático."""
        components = (
            ("PatientLookupIndex", lambda: PatientLookupIndex(secret_key="")),
            ("AuditIntegrityService", lambda: AuditIntegrityService(secret_key="")),
            ("DataProtector", lambda: DataProtector(enabled=False, secret_key="")),
            (
                "InMemoryRateLimiter",
                lambda: InMemoryRateLimiter(
                    secret_key="",
                    window_seconds=60,
                    source_limit=10,
                    session_limit=10,
                    write_source_limit=5,
                    write_session_limit=5,
                ),
            ),
            (
                "AuthLockoutRepository",
                lambda: AuthLockoutRepository(
                    database_path=self.database_path,
                    secret_key="",
                    login_failure_window_minutes=15,
                    login_failure_limit_username=3,
                    login_failure_limit_source=5,
                    login_lockout_minutes=10,
                ),
            ),
        )
        for name, factory in components:
            with self.assertRaises(RuntimeError, msg=f"{name} deveria recusar secret_key vazia"):
                factory()

        # Whitespace-only também deve recusar — não permite drift acidental.
        with self.assertRaises(RuntimeError):
            PatientLookupIndex(secret_key="   ")

    def test_plaintext_at_rest_is_rejected_in_production(self) -> None:
        """Recusa subir em produção com a criptografia em repouso desligada.

        Sem essa verificação, um deploy com APP_ENCRYPT_DATA_AT_REST=false gravaria PII de
        pacientes em claro no banco sem nenhum aviso em runtime.
        """
        with patch("app.services.data_protection.APP_ENV", "production"):
            with self.assertRaisesRegex(RuntimeError, "APP_ENCRYPT_DATA_AT_REST"):
                DataProtector(enabled=False, secret_key="runtime-secret-key")

    def test_plaintext_at_rest_allowed_in_production_with_override_flag(self) -> None:
        """Permite plaintext em produção apenas com APP_ALLOW_PLAINTEXT_AT_REST=true.

        O override existe para infra que cifra por fora (ex.: TDE/disco cifrado)
        e aceita formalmente o tradeoff — espelha o padrão do guard de biometria.
        """
        with patch("app.services.data_protection.APP_ENV", "production"), patch(
            "app.services.data_protection.APP_ALLOW_PLAINTEXT_AT_REST", True
        ):
            protector = DataProtector(enabled=False, secret_key="runtime-secret-key")
            self.assertIsInstance(protector, DataProtector)


if __name__ == "__main__":
    unittest.main()
