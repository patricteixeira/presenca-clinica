from __future__ import annotations

import json
import shutil
import threading
import unittest
from pathlib import Path

from app.database import DatabaseError, get_connection
from app.services.audit_service import AuditIntegrityError, AuditService
from app.services.auth_common import ROLE_ADMIN, ROLE_RECEPCAO
from app.services.auth_security import AuthSecurityService
from app.services.auth_service import (
    AuthService,
    SESSION_STAGE_ACTIVE,
)
from tests.postgres_helpers import drop_test_schema, require_postgres_url


class AuthAndAuditTests(unittest.TestCase):
    """Agrupa testes automatizados dos fluxos de autenticação e auditoria."""
    def setUp(self) -> None:
        """Prepara o ambiente isolado necessário para cada teste."""
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        self.base_path = temp_root / f"auth_audit_{self._testMethodName}"
        if self.base_path.exists():
            shutil.rmtree(self.base_path, ignore_errors=True)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.database_path = self.base_path / "test.db"
        require_postgres_url()
        # B-02: dropa schema residual de runs anteriores antes de (re)inicializar.
        drop_test_schema(self.database_path)
        self.secret_key = "audit-secret-key"
        self.auth_service = AuthService(
            database_path=self.database_path,
            secret_key=self.secret_key,
            login_failure_limit_username=3,
            login_failure_limit_source=4,
            login_lockout_minutes=10,
            login_failure_window_minutes=15,
            initialize_runtime=True,
        )
        self.audit_service = AuditService(
            database_path=self.database_path,
            secret_key=self.secret_key,
            initialize_runtime=True,
        )
        self.admin = self.auth_service.create_initial_admin(
            username="admin.root",
            password="SenhaAdministradorMuitoForte123",
        )

    def tearDown(self) -> None:
        """Remove os artefatos temporários e dropa todos os schemas criados pelo teste (B-02)."""
        drop_test_schema(self.database_path)
        shutil.rmtree(self.base_path, ignore_errors=True)

    def test_audit_sanitizer_redacts_reason_but_keeps_reason_code(self) -> None:
        """Q-05: chave `reason` em metadata vira [redacted]; `reason_code` passa."""
        log = self.audit_service.log_event(
            actor_user_id=self.admin.id,
            action="security.test",
            status="failure",
            metadata={
                "reason": "texto livre sensível que não deveria vazar",
                "reason_code": "lockout",
                "reason_hash": "abc123",
                "reason_length": 7,
            },
        )
        metadata = json.loads(log.metadata_json)
        self.assertEqual(metadata["reason"], "[redacted]")
        self.assertEqual(metadata["reason_code"], "lockout")
        self.assertEqual(metadata["reason_hash"], "abc123")
        self.assertEqual(metadata["reason_length"], 7)

    def test_mfa_enrollment_preserves_existing_registration(self) -> None:
        """Cadastro inicial repetido preserva o MFA existente e retorna None."""
        import pyotp

        original = pyotp.random_base32()
        first = self.auth_service.complete_mfa_enrollment(
            self.admin, secret=original, code=pyotp.TOTP(original).now(), backup_codes=[]
        )
        replacement = pyotp.random_base32()
        repeated = self.auth_service.complete_mfa_enrollment(
            self.admin, secret=replacement, code=pyotp.TOTP(replacement).now(), backup_codes=[]
        )
        self.assertIsNone(repeated)
        self.assertEqual(self.auth_service.mfa.get_state(self.admin.id), first)

    def test_mfa_repository_does_not_replace_existing_registration(self) -> None:
        """Conflito de user_id na persistência não atualiza o cadastro inicial."""
        first = self.auth_service.mfa.upsert_enrollment(
            self.admin.id, secret="JBSWY3DPEHPK3PXP", backup_code_hashes=("original-hash",)
        )
        repeated = self.auth_service.mfa.upsert_enrollment(
            self.admin.id, secret="KRSXG5DSNFXGOIDB", backup_code_hashes=()
        )
        self.assertIsNone(repeated)
        self.assertEqual(self.auth_service.mfa.get_state(self.admin.id), first)

    def test_admin_reset_user_mfa_forces_reenrollment(self) -> None:
        """Reset de MFA (ação de admin) limpa o cadastro: o usuário volta ao enrollment.

        Cenário real: usuário perdeu o dispositivo TOTP e os códigos de backup. Não há
        autosserviço seguro para isso (seria um bypass do próprio MFA); a recuperação é
        um ato administrativo que zera o segundo fator e força novo cadastro no login.
        """
        import pyotp

        user = self.auth_service.create_user(
            username="recep.mfa",
            password="SenhaRecepcaoMuitoForte123",
            role=ROLE_RECEPCAO,
        )
        secret, backup_codes, _qr = self.auth_service.start_mfa_enrollment(user)
        state = self.auth_service.complete_mfa_enrollment(
            user,
            secret=secret,
            code=pyotp.TOTP(secret).now(),
            backup_codes=backup_codes,
        )
        self.assertIsNotNone(state)
        self.assertTrue(self.auth_service.is_mfa_enrolled(user))

        did_reset = self.auth_service.reset_user_mfa(user.id)

        self.assertTrue(did_reset)
        self.assertFalse(self.auth_service.is_mfa_enrolled(user))
        # Resetar de novo um usuário sem MFA é idempotente (retorna False, sem erro).
        self.assertFalse(self.auth_service.reset_user_mfa(user.id))

    def test_password_length_limits_block_short_and_oversize_passwords(self) -> None:
        """Valida o intervalo de senha 12-128 caracteres (B-03: limita amplificação PBKDF2)."""
        # Senha curta demais é rejeitada.
        with self.assertRaisesRegex(ValueError, "12 e 128"):
            self.auth_service.create_user(
                username="curta",
                password="abc123",
                role=ROLE_RECEPCAO,
            )
        # Senha grande demais é rejeitada (antes do fix, 256 era aceito).
        with self.assertRaisesRegex(ValueError, "12 e 128"):
            self.auth_service.create_user(
                username="grande",
                password="A" * 129,
                role=ROLE_RECEPCAO,
            )
        # Limite superior exato é aceito.
        user = self.auth_service.create_user(
            username="limite",
            password="A" * 128,
            role=ROLE_RECEPCAO,
        )
        self.assertEqual(user.username, "limite")

    def test_password_hash_rejects_iteration_counts_outside_bounds(self) -> None:
        """Rejeita hash adulterado com PBKDF2 fraco ou exagerado."""
        security = AuthSecurityService(secret_key=self.secret_key)
        encoded = security.hash_password("SenhaSuperSegura123")
        parts = encoded.split("$")

        low_iterations = "$".join([parts[0], "1", parts[2], parts[3]])
        high_iterations = "$".join(
            [parts[0], str(security.MAX_PBKDF2_ITERATIONS + 1), parts[2], parts[3]]
        )

        self.assertFalse(security.verify_password("SenhaSuperSegura123", low_iterations))
        self.assertFalse(security.verify_password("SenhaSuperSegura123", high_iterations))

    def test_last_active_admin_cannot_be_disabled_or_downgraded(self) -> None:
        """Valida que o último administrador ativo não pode ser desativado nem rebaixado."""
        with self.assertRaisesRegex(ValueError, "último administrador ativo"):
            self.auth_service.update_user(
                self.admin.id,
                role=ROLE_ADMIN,
                is_active=False,
            )

        with self.assertRaisesRegex(ValueError, "último administrador ativo"):
            self.auth_service.update_user(
                self.admin.id,
                role=ROLE_RECEPCAO,
                is_active=True,
            )

    def test_audit_service_redacts_sensitive_metadata_and_hashes_source(self) -> None:
        """Valida que a auditoria mascara metadados sensíveis e registra a origem em hash."""
        log = self.audit_service.log_event(
            actor_user_id=self.admin.id,
            action="security.access_denied",
            entity_type="permission",
            status="denied",
            route="/patients",
            source="10.20.30.40",
            metadata={
                "role": "auditoria",
                "permission": "patients:edit",
                "full_name": "Maria Clara",
                "document_id": "DOC-001",
                "medical_record": "PRONT-001",
                "patient_id": 42,
                "password_rotated": False,
            },
        )

        metadata = json.loads(log.metadata_json)
        self.assertEqual(metadata["role"], "auditoria")
        self.assertEqual(metadata["permission"], "patients:edit")
        self.assertEqual(metadata["password_rotated"], False)
        self.assertEqual(metadata["full_name"], "[redacted]")
        self.assertEqual(metadata["document_id"], "[redacted]")
        self.assertEqual(metadata["medical_record"], "[redacted]")
        self.assertEqual(metadata["patient_id"], "[redacted]")
        self.assertNotEqual(log.source_hash, "10.20.30.40")
        self.assertTrue(log.source_hash)
        self.assertTrue(log.event_hash)
        self.assertTrue(self.audit_service.verify_chain())

    def test_audit_chain_tampering_is_not_rebuilt_on_restart(self) -> None:
        """Valida que adulteração da cadeia não e reconstruida silenciosamente após reinicio."""
        first = self.audit_service.log_event(
            actor_user_id=self.admin.id,
            action="auth.login",
            entity_type="session",
            route="/login",
            source="127.0.0.1",
        )
        self.audit_service.log_event(
            actor_user_id=self.admin.id,
            action="patient.created",
            entity_type="patient",
            entity_id=1,
            route="/patients",
            source="127.0.0.1",
        )
        self.assertTrue(self.audit_service.verify_chain())

        with get_connection(database_path=self.database_path) as connection:
            connection.execute(
                "UPDATE audit_logs SET event_hash = %s WHERE id = %s",
                ("hash-adulterado", first.id),
            )

        restarted = AuditService(
            database_path=self.database_path,
            secret_key=self.secret_key,
        )
        self.assertFalse(restarted.verify_chain())

    def test_audit_runtime_rejects_different_secret_before_continuing_the_chain(self) -> None:
        """Valida que a trilha não continua gravando quando o banco foi aberto com outro segredo."""
        self.audit_service.log_event(
            actor_user_id=self.admin.id,
            action="auth.login",
            entity_type="session",
            route="/login",
            source="127.0.0.1",
        )

        restarted = AuditService(
            database_path=self.database_path,
            secret_key="segredo-auditoria-diferente",
            initialize_runtime=True,
        )
        self.assertFalse(restarted.is_runtime_secret_compatible())
        self.assertFalse(restarted.verify_chain())
        with self.assertRaisesRegex(AuditIntegrityError, "outro segredo"):
            restarted.log_event(
                actor_user_id=self.admin.id,
                action="audit.viewed",
                entity_type="audit_log",
                route="/audit",
                source="127.0.0.1",
            )

    def test_audit_concurrent_writes_keep_chain_valid(self) -> None:
        """Valida que escritas concorrentes preservam a integridade da cadeia de auditoria."""
        thread_count = 8
        barrier = threading.Barrier(thread_count)
        errors: list[Exception] = []

        def worker(index: int) -> None:
            service = AuditService(
                database_path=self.database_path,
                secret_key=self.secret_key,
            )
            try:
                barrier.wait()
                service.log_event(
                    actor_user_id=self.admin.id,
                    action=f"test.concurrent_{index}",
                    entity_type="audit_log",
                    entity_id=index,
                    route="/audit",
                    source=f"127.0.0.{index}",
                )
            except (threading.BrokenBarrierError, RuntimeError, OSError, DatabaseError) as error:  # pragma: no cover
                errors.append(error)

        threads = [
            threading.Thread(target=worker, args=(index,), daemon=True)
            for index in range(thread_count)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(errors, [])
        restarted = AuditService(
            database_path=self.database_path,
            secret_key=self.secret_key,
        )
        self.assertEqual(restarted.count_logs(), thread_count)
        self.assertTrue(restarted.verify_chain())

    def test_audit_chain_verification_is_reused_until_revision_changes(self) -> None:
        """Valida que a verificação da cadeia é reaproveitada até que a revisão seja alterada."""
        self.audit_service.log_event(
            actor_user_id=self.admin.id,
            action="auth.login",
            entity_type="session",
            route="/login",
            source="127.0.0.1",
        )
        original_fetch = self.audit_service.repository.fetch_chain_rows
        fetch_calls = 0

        def counted_fetch():
            nonlocal fetch_calls
            fetch_calls += 1
            return original_fetch()

        self.audit_service.repository.fetch_chain_rows = counted_fetch
        try:
            self.assertTrue(self.audit_service.verify_chain())
            self.assertTrue(self.audit_service.verify_chain())
            self.assertEqual(fetch_calls, 1)

            self.audit_service.log_event(
                actor_user_id=self.admin.id,
                action="audit.viewed",
                entity_type="audit_log",
                route="/audit",
                source="127.0.0.1",
            )
            self.assertTrue(self.audit_service.verify_chain())
            self.assertEqual(fetch_calls, 1)

            with get_connection(database_path=self.database_path) as connection:
                connection.execute(
                    "UPDATE audit_logs SET event_hash = %s WHERE id = 1",
                    ("hash-adulterado",),
                )
            self.assertFalse(self.audit_service.verify_chain())
            self.assertEqual(fetch_calls, 2)
        finally:
            self.audit_service.repository.fetch_chain_rows = original_fetch

    def test_login_lockout_applies_by_username_and_source(self) -> None:
        """Valida que o bloqueio de login é aplicado por usuário e por origem."""
        first = self.auth_service.authenticate(
            username="admin.root",
            password="senha-errada",
            source="10.0.0.8",
        )
        second = self.auth_service.authenticate(
            username="admin.root",
            password="senha-errada",
            source="10.0.0.8",
        )
        third = self.auth_service.authenticate(
            username="admin.root",
            password="senha-errada",
            source="10.0.0.8",
        )

        self.assertEqual(first.status, "invalid_credentials")
        self.assertEqual(second.status, "invalid_credentials")
        self.assertEqual(third.status, "locked")
        self.assertGreater(third.retry_after_seconds, 0)

        blocked = self.auth_service.authenticate(
            username="admin.root",
            password="SenhaAdministradorMuitoForte123",
            source="10.0.0.8",
        )
        self.assertEqual(blocked.status, "locked")

        other_source = self.auth_service.authenticate(
            username="admin.root",
            password="SenhaAdministradorMuitoForte123",
            source="10.0.0.9",
        )
        self.assertEqual(other_source.status, "success")

        self.auth_service.clear_login_throttles(
            username="admin.root",
            source="10.0.0.8",
        )
        recovered = self.auth_service.authenticate(
            username="admin.root",
            password="SenhaAdministradorMuitoForte123",
            source="10.0.0.8",
        )
        self.assertEqual(recovered.status, "success")
        self.assertEqual(recovered.user.id, self.admin.id)
        self.assertEqual(recovered.auth_stage, SESSION_STAGE_ACTIVE)

    def test_admin_login_starts_active(self) -> None:
        """Valida que o login do administrador cria uma sessão ativa diretamente."""
        login = self.auth_service.authenticate(
            username="admin.root",
            password="SenhaAdministradorMuitoForte123",
            source="127.0.0.1",
        )
        self.assertEqual(login.status, "success")
        self.assertEqual(login.auth_stage, SESSION_STAGE_ACTIVE)

    def test_setup_token_expires_and_is_consumed_once(self) -> None:
        """Valida que o token de bootstrap expira e não pode ser reutilizado."""
        setup_token = self.auth_service.create_setup_token(source="127.0.0.1")
        self.assertTrue(
            self.auth_service.validate_setup_token(
                source="127.0.0.1",
                token=setup_token,
            )
        )
        self.assertFalse(
            self.auth_service.validate_setup_token(
                source="127.0.0.1",
                token=setup_token,
            )
        )

        expired_token = self.auth_service.create_setup_token(source="127.0.0.1")
        expired_token_id = expired_token.split(".", 2)[0]
        with get_connection(database_path=self.database_path) as connection:
            connection.execute(
                "UPDATE setup_tokens SET expires_at = %s WHERE token_id = %s",
                ("2000-01-01T00:00:00Z", expired_token_id),
            )
        self.assertFalse(
            self.auth_service.validate_setup_token(
                source="127.0.0.1",
                token=expired_token,
            )
        )

    def test_reauth_lockout_is_isolated_from_login(self) -> None:
        """Valida que o bloqueio de reautenticação permanece isolado do login."""
        first = self.auth_service.authenticate_reauth(
            user=self.admin,
            password="senha-errada",
            source="10.0.0.9",
        )
        second = self.auth_service.authenticate_reauth(
            user=self.admin,
            password="senha-errada",
            source="10.0.0.9",
        )
        third = self.auth_service.authenticate_reauth(
            user=self.admin,
            password="senha-errada",
            source="10.0.0.9",
        )

        self.assertEqual(first.status, "invalid_credentials")
        self.assertEqual(second.status, "invalid_credentials")
        self.assertEqual(third.status, "locked")
        self.assertGreater(third.retry_after_seconds, 0)

        login = self.auth_service.authenticate(
            username="admin.root",
            password="SenhaAdministradorMuitoForte123",
            source="10.0.0.9",
        )
        self.assertEqual(login.status, "success")


if __name__ == "__main__":
    unittest.main()
