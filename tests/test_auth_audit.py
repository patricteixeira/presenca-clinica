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

    def test_mfa_step_cannot_be_used_twice(self) -> None:
        import pyotp

        secret = pyotp.random_base32()
        code = pyotp.TOTP(secret).now()
        self.assertIsNotNone(self.auth_service.complete_mfa_enrollment(self.admin, secret=secret, code=code, backup_codes=[]))
        self.assertFalse(self.auth_service.verify_mfa_challenge(self.admin, code))

    def test_unknown_session_stage_is_denied(self) -> None:
        token, _ = self.auth_service.create_session(user=self.admin, auth_stage="desconhecido")
        self.assertIsNone(self.auth_service.get_authenticated_session(token))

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

        token, _ = self.auth_service.create_session(user=user)
        did_reset = self.auth_service.reset_user_mfa(user.id)
        self.assertIsNone(self.auth_service.get_authenticated_session(token))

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

    def test_cis_inactive_unit_revokes_pending_access(self):
        auth = self.auth_service
        unit = auth.create_unit(name="Unidade QA")
        user = auth.create_user(username="usuario.qa", password="Uma frase de controle 09",
                                role=ROLE_RECEPCAO, unit_id=unit.id)
        auth.mfa.upsert_enrollment(user.id, secret="valor-sintetico", backup_code_hashes=())
        self.assertTrue(auth.controls.request_reset(user.id, self.admin.id))
        token, session = auth.create_session(user=user)
        auth.update_unit(unit.id, name=unit.name, is_active=False)
        self.assertFalse(auth.sessions.is_current(token, session.csrf_token, ""))
        self.assertFalse(auth.controls.recovery_open(user.id))
        self.assertFalse(auth.controls.request_reset(user.id, self.admin.id))
        auth.update_unit(unit.id, name=unit.name, is_active=True)
        self.assertIsNone(auth.get_authenticated_session(token))

    def test_cis_check_grant_again_at_recovery_commit(self):
        from unittest.mock import patch
        auth = self.auth_service
        user = auth.create_user(username="conta.qa", password="Uma frase de controle 10", role=ROLE_RECEPCAO)
        auth.mfa.upsert_enrollment(user.id, secret="sintetico", backup_code_hashes=())
        self.assertTrue(auth.controls.request_reset(user.id, self.admin.id))
        state = auth.mfa.recovery_state(user.username)
        with patch("app.services.access_policy.allowed", return_value=False), \
                patch.object(auth.controls, "_consume_factors") as consume:
            self.assertRaises(ValueError, auth.controls.recover, state, 10, "teste", "valor-sintetico")
            consume.assert_not_called()

    def test_cis_grant_required_for_creation_change_and_recovery(self):
        from unittest.mock import patch
        import os
        import tempfile
        from tests.test_cis_controls import grant
        from scripts.review_inventory import reconcile_accounts
        auth = self.auth_service
        unit = auth.create_unit(name="Unidade Teste")
        credentials = dict(username="operacao.qa", password="Amostra de teste 94")
        policy = {self.admin.username: grant()}
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ):
            path = Path(folder) / "grants.json"
            os.environ["APP_ACCESS_POLICY_FILE"] = str(path)
            path.write_text(json.dumps(policy))
            self.assertRaises(ValueError, auth.create_user, **credentials, role=ROLE_RECEPCAO, unit_id=unit.id)
            policy["operacao.qa"] = grant(role=ROLE_RECEPCAO, unit_id=unit.id)
            path.write_text(json.dumps(policy))
            user = auth.create_user(**credentials, role=ROLE_RECEPCAO, unit_id=unit.id)
            self.assertRaises(ValueError, auth.update_user, user.id, role=ROLE_ADMIN, is_active=True)
            self.assertEqual(reconcile_accounts(self.database_path)["divergencias"], 0)
            auth.mfa.upsert_enrollment(user.id, secret="segredo-de-teste", backup_code_hashes=())
            self.assertTrue(auth.controls.request_reset(user.id, self.admin.id))
            self.assertIsNotNone(auth.mfa.recovery_state(user.username))
            del policy[user.username]
            path.write_text(json.dumps(policy))
            self.assertIsNone(auth.mfa.recovery_state(user.username))
            self.assertFalse(auth.controls.request_reset(user.id, self.admin.id))
            self.assertEqual(reconcile_accounts(self.database_path)["divergencias"], 1)
            self.assertIsNone(auth.authenticate(**credentials).user)
            auth.update_user(user.id, role=ROLE_RECEPCAO, is_active=False)
            self.assertFalse(auth.get_user(user.id).is_active)

    def test_cis_session_revoked_on_policy_change(self):
        import os
        import tempfile
        from unittest.mock import patch
        from tests.test_cis_controls import grant
        auth = self.auth_service
        token, session = auth.create_session(user=self.admin)
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ):
            path = Path(folder) / "grants.json"
            os.environ["APP_ACCESS_POLICY_FILE"] = str(path)
            path.write_text(json.dumps({self.admin.username: grant()}))
            self.assertIsNotNone(auth.get_authenticated_session(token))
            self.assertTrue(auth.sessions.is_current(token, session.csrf_token, ""))
            path.write_text("{}")
            self.assertFalse(auth.sessions.is_current(token, session.csrf_token, ""))
            self.assertIsNone(auth.get_authenticated_session(token))
            self.assertIsNone(auth.get_session_by_id(session.id))

    def test_cis_defunct_first_approver_cannot_authorize(self):
        from unittest.mock import patch
        auth = self.auth_service
        other = auth.create_user(username="segundo.qa", password="Teste extra de controle 4", role=ROLE_ADMIN)
        target = auth.create_user(username="conta.qa", password="Outra conta de controle 4", role=ROLE_RECEPCAO)
        voters = frozenset((self.admin.id, other.id))
        self.assertFalse(auth.controls.approve("mfa", target.id, self.admin.id, designated=voters))
        with patch("app.services.access_policy.allowed", side_effect=lambda username, *_: username == other.username):
            self.assertFalse(auth.controls.approve("mfa", target.id, other.id, designated=voters))

    def test_acceptance_production_unit(self) -> None:
        from unittest.mock import patch
        auth = self.auth_service
        credentials = dict(username="atendimento", password="TesteLocalUnidade_123")
        user = auth.create_user(**credentials, role=ROLE_RECEPCAO)
        token, _ = auth.create_session(user=user)
        with patch("app.services.auth_service.APP_ENV", "production"):
            self.assertIsNone(auth.get_authenticated_session(token))
            self.assertIsNone(auth.authenticate(**credentials).user)
            self.assertRaises(ValueError, auth.update_user, user.id, role=ROLE_RECEPCAO, is_active=True)
            unit = auth.create_unit(name="Local")
            auth.update_user(user.id, role=ROLE_RECEPCAO, is_active=True, unit_id=unit.id)
            self.assertIsNotNone(auth.authenticate(**credentials).user)
            auth.update_unit(unit.id, name=unit.name, is_active=False)
            self.assertIsNone(auth.authenticate(**credentials).user)

    def test_acceptance_dormant_account(self) -> None:
        auth = self.auth_service
        with get_connection(self.database_path) as connection:
            connection.execute("UPDATE users SET access_reference = CURRENT_TIMESTAMP - INTERVAL '46 days'")
        credentials = dict(username=self.admin.username, password="SenhaAdministradorMuitoForte123")
        self.assertIsNone(auth.authenticate(**credentials).user)
        auth.update_user(self.admin.id, role=ROLE_ADMIN, is_active=True)
        self.assertIsNone(auth.authenticate(**credentials).user)

    def test_acceptance_runtime_refuses_database_owner(self) -> None:
        from app.database import require_restricted_database
        self.assertRaises(RuntimeError, require_restricted_database, self.database_path)

    def test_acceptance_independent_otp_limits(self) -> None:
        for i in range(3):
            self.auth_service.register_failed_mfa("admin.root", f"origem-{i}")
        self.auth_service.clear_login_throttles(username="admin.root")
        self.assertTrue(self.auth_service.get_mfa_locked_until("admin.root", "outra"))
        self.assertFalse(self.auth_service.get_mfa_locked_until("outro", "outra"))

    def test_acceptance_auditor_sees_own_events_only(self) -> None:
        user = self.auth_service.create_user(username="teste.filtro", password="Frase somente para QA", role="auditoria")
        for uid in (self.admin.id, user.id):
            self.audit_service.log_event(actor_user_id=uid, action="account.viewed")
        logs = self.audit_service.list_logs(actor_id=user.id)
        self.assertEqual([log.actor_user_id for log in logs], [user.id])
        self.assertEqual(self.audit_service.count_logs(actor_id=user.id), 1)

    def test_l3_audit_cache_rechecks_after_concurrent_revision(self) -> None:
        from unittest.mock import patch
        audit = self.audit_service
        self.assertTrue(audit.verify_chain())
        revision = audit.repository.get_chain_revision()
        with patch.object(audit.repository, "get_chain_revision", return_value=revision + 2):
            audit._advance_chain_cache_after_append()
            with patch.object(audit.repository, "fetch_chain_rows", wraps=audit.repository.fetch_chain_rows) as read:
                self.assertTrue(audit.verify_chain())
                read.assert_called_once()

    def test_l3_atomic_mfa_revocation(self) -> None:
        auth = self.auth_service
        control = auth.controls
        other = auth.create_user(username="segundo.qa", password="Conta de teste secundária", role="admin")
        target = auth.create_user(username="alvo.qa", password="Operador de teste local", role="auditoria")
        auth.mfa.upsert_enrollment(target.id, secret="TESTE", backup_code_hashes=())
        self.assertIn("cadastrado", control.notice(target.id))
        token, _ = auth.create_session(user=target)
        self.assertTrue(control.request_reset(target.id, other.id))
        ids = frozenset({self.admin.id, other.id})
        self.assertFalse(control.approve("mfa", target.id, self.admin.id, designated=ids))
        self.assertTrue(auth.is_mfa_enrolled(target))
        self.assertTrue(control.approve("mfa", target.id, other.id, designated=ids))
        self.assertFalse(auth.is_mfa_enrolled(target))
        self.assertFalse(control.recovery_open(target.id))
        self.assertIsNone(auth.get_authenticated_session(token))

    def test_l3_expiry_and_count_limit(self) -> None:
        from app.database import get_connection
        controls = self.auth_service.controls
        for _ in range(100):
            self.assertTrue(controls.reserve_photo(self.admin.id, 1))
        self.assertFalse(controls.reserve_photo(self.admin.id, 1))
        with get_connection(self.database_path) as db:
            db.execute("UPDATE photo_usage SET used_on = CURRENT_DATE - 1")
            db.execute("UPDATE users SET notice = 'anterior', notice_at = now() - interval '8 days', "
                       "reset_until = now() - interval '1 minute'")
        self.assertFalse(controls.recovery_open(self.admin.id))
        from scripts.review_retention import cleanup_expired
        cleanup_expired(self.database_path)
        with get_connection(self.database_path) as db:
            self.assertFalse(db.execute("SELECT 1 FROM users WHERE notice <> '' OR reset_until IS NOT NULL").fetchone())
        self.assertTrue(controls.reserve_photo(self.admin.id, 1))

    def test_controls_recovery_checks_all_slots_even_without_grant(self) -> None:
        from unittest.mock import patch
        auth = self.auth_service
        for name in ("ausente.qa", self.admin.username):
            with patch("app.services.two_factor.verify_backup_code", return_value=False) as verify, \
                    patch("app.services.two_factor.matching_totp_step", return_value=None) as totp:
                self.assertRaises(ValueError, auth.recover_password, name, "123456", "Q" * 24, "Nova frase para testes")
            self.assertEqual(verify.call_count, 10)
            totp.assert_called_once()

    def test_controls_backup_path_never_opens_totp(self) -> None:
        from unittest.mock import patch
        from app.services import two_factor
        code = two_factor.generate_backup_codes(1)[0]
        mfa = self.auth_service.mfa
        mfa.upsert_enrollment(self.admin.id, secret=two_factor.generate_totp_secret(),
                              backup_code_hashes=(two_factor.hash_backup_code(code),))
        with patch.object(mfa, "_decrypt_secret", side_effect=AssertionError):
            self.assertTrue(self.auth_service.verify_mfa_challenge(self.admin, code))
            self.assertFalse(self.auth_service.verify_mfa_challenge(self.admin, code))

    def test_controls_totp_does_not_read_backup_hashes(self) -> None:
        from unittest.mock import patch
        from app.services import two_factor
        import pyotp
        secret = two_factor.generate_totp_secret()
        mfa = self.auth_service.mfa
        mfa.upsert_enrollment(self.admin.id, secret=secret, backup_code_hashes=())
        with patch.object(mfa, "_decode_hashes", side_effect=AssertionError):
            self.assertTrue(self.auth_service.verify_mfa_challenge(self.admin, pyotp.TOTP(secret).now()))

    def test_controls_audit_verification_covers_entire_chain(self) -> None:
        from unittest.mock import patch
        audit = self.audit_service
        for _ in range(3):
            audit.log_event(actor_user_id=self.admin.id, action="test.revisao")
        rows = [dict(r) for r in audit.repository.fetch_chain_rows()]
        rows[0]["event_hash"] = ""
        with patch.object(audit.integrity, "event_hash", wraps=audit.integrity.event_hash) as compute:
            self.assertFalse(audit.integrity.verify_rows(rows))
        self.assertEqual(compute.call_count, len(rows))

    def test_controls_database_time_required_in_production(self) -> None:
        from unittest.mock import patch
        from app.services import two_factor
        import pyotp
        secret = two_factor.generate_totp_secret()
        self.auth_service.mfa.upsert_enrollment(self.admin.id, secret=secret, backup_code_hashes=())
        with patch("app.services.auth_service.APP_ENV", "production"), \
                patch.object(self.auth_service.mfa, "database_time", return_value=1.0, create=True):
            with self.assertRaisesRegex(RuntimeError, "horário"):
                self.auth_service.verify_mfa_challenge(self.admin, pyotp.TOTP(secret).now())

    def test_controls_cleanup_keeps_only_live_setup_tokens(self) -> None:
        from scripts.review_retention import cleanup_expired
        from app.database import get_connection
        with get_connection(self.database_path) as db:
            db.execute("INSERT INTO setup_tokens(token_id,source_hash,created_at,expires_at) VALUES "
                       "('a','origem1','','2001-01-01T00:00:00Z'), ('b','origem2','','2999-01-01T00:00:00Z')")
        cleanup_expired(self.database_path)
        cleanup_expired(self.database_path)
        with get_connection(self.database_path) as db:
            tokens = db.execute("SELECT token_id FROM setup_tokens").fetchall()
        self.assertEqual([row["token_id"] for row in tokens], ["b"])

    def test_l3_quota_is_atomic(self) -> None:
        controls = self.auth_service.controls
        self.assertTrue(controls.reserve_photo(self.admin.id, 7_999_900))
        self.assertFalse(controls.reserve_photo(self.admin.id, 101))
        self.assertTrue(controls.reserve_photo(self.admin.id, 100))
        self.assertFalse(controls.reserve_photo(self.admin.id, 1))

    def test_l3_two_distinct_approvers(self) -> None:
        controls = self.auth_service.controls
        second = self.auth_service.create_user(username="segundo.qa", password="Conta de teste secundária", role="admin")
        target = self.auth_service.create_user(username="alvo.qa", password="Operador de teste local", role="auditoria")
        designated = frozenset({self.admin.id, second.id})
        self.assertFalse(controls.approve("mfa", target.id, self.admin.id, designated=designated))
        self.assertFalse(controls.approve("mfa", target.id, self.admin.id, designated=designated))
        self.assertTrue(controls.approve("mfa", target.id, second.id, designated=designated))
        self.assertFalse(controls.approve("mfa", target.id, second.id, designated=designated))
        self.auth_service.update_user(second.id, role="auditoria", is_active=True)
        self.assertFalse(controls.approve("mfa", target.id, self.admin.id, designated=designated))
        with self.assertRaises(PermissionError):
            controls.approve("mfa", target.id, second.id, designated=designated)

    def test_l3_enrollment_status_without_secrets(self) -> None:
        from unittest.mock import patch
        with patch.object(self.auth_service.mfa, "get_state", side_effect=AssertionError):
            self.assertFalse(self.auth_service.is_mfa_enrolled(self.admin))
        from app.database import get_connection
        with get_connection(database_path=self.database_path) as conn:
            self.assertEqual(conn.execute("SHOW lock_timeout").fetchone()["lock_timeout"], "3s")
            self.assertEqual(conn.execute("SHOW statement_timeout").fetchone()["statement_timeout"], "10s")

    def test_acceptance_password_context_and_whitespace(self) -> None:
        self.assertRaises(ValueError, self.auth_service.create_user, username="exemplo.qa",
                          password="Presença Clínica 2026", role="recepcao")
        self.assertRaises(ValueError, self.auth_service.create_user, username="exemplo.qa",
                          password="Exemplo.qa2026", role="recepcao")
        value = " espaço literal no fim "
        token, _ = self.auth_service.create_session(user=self.admin)
        self.auth_service.change_password(self.auth_service.get_authenticated_session(token), value)
        self.assertTrue(self.auth_service.verify_user_password(self.admin, value))

    def test_acceptance_session_creation_is_serialized(self) -> None:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=4) as pool:
            tokens = list(pool.map(lambda _: self.auth_service.create_session(user=self.admin)[0], range(4)))
        self.assertEqual(sum(bool(self.auth_service.get_authenticated_session(token)) for token in tokens), 1)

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
        self.assertEqual(other_source.status, "locked")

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
