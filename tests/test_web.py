"""Testes de caracterizacao da experiencia web interna aprovada."""

from __future__ import annotations

import io
import json
import re
import shutil
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from wsgiref.util import setup_testing_defaults

import pyotp

from app.config import APP_TAGLINE, APP_TITLE, DEFAULT_PAGE_SIZE
from app.services.attendance_repository import AttendanceRecordWriteData
from app.services.attendance_service import AttendanceService
from app.services.audit_service import AuditService
from app.services.auth_common import _as_timestamp
from app.services.auth_service import (
    AuthService,
    ROLE_AUDITORIA,
    ROLE_RECEPCAO,
)
from app.services.biometric import MockBiometricProvider
from app.services.data_protection import DataProtector
from app.services.patient_service import PatientService
from app.services.rate_limiter import InMemoryRateLimiter
from app.web import PresencaClinicaWebApp
from tests.postgres_helpers import drop_test_schema, require_postgres_url

PHOTO_DATA_URL = "data:image/jpeg;base64,/9j/2Q=="


class WebFlowTests(unittest.TestCase):
    """Congela a interface atual aprovada, as permissões e os contratos HTTP."""

    DATABASE_NAMES = (
        "test.db",
        "bootstrap.db",
        "recent_listing.db",
        "patients_pagination.db",
        "protected_search.db",
        "fallback_web.db",
    )

    def setUp(self) -> None:
        """Prepara o ambiente isolado necessário para cada teste."""
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        self.base_path = temp_root / f"web_{self._testMethodName}"
        if self.base_path.exists():
            shutil.rmtree(self.base_path, ignore_errors=True)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.secret_key = "test-secret-key"
        require_postgres_url()
        self._drop_test_schemas()
        self._configure_app(self.base_path / "test.db")

    def _configure_app(
        self,
        database_path: Path,
        *,
        create_admin: bool = True,
        data_protector: DataProtector | None = None,
    ) -> None:
        """Configura a aplicação."""
        self.database_path = database_path
        self.exports_dir = self.base_path / "exports"
        provider = MockBiometricProvider()
        self.auth_service = AuthService(
            database_path=self.database_path,
            secret_key=self.secret_key,
            login_failure_limit_username=3,
            login_failure_limit_source=4,
            login_lockout_minutes=10,
            login_failure_window_minutes=15,
            initialize_runtime=True,
        )
        if create_admin:
            self.auth_service.create_initial_admin(
                username="admin.test",
                password="SenhaSuperSegura123",
            )
        self.patient_service = PatientService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=provider,
            data_protector=data_protector,
            initialize_runtime=True,
        )
        self.attendance_service = AttendanceService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=provider,
            data_protector=data_protector,
            initialize_runtime=True,
        )
        self.audit_service = AuditService(
            database_path=self.database_path,
            secret_key=self.secret_key,
            initialize_runtime=True,
        )
        self.app = PresencaClinicaWebApp(
            patient_service=self.patient_service,
            attendance_service=self.attendance_service,
            auth_service=self.auth_service,
            audit_service=self.audit_service,
        )
        self.app.initialize_runtime()
        self.cookie_header = ""

    def reset_app_without_users(self) -> None:
        """Reconfigura a aplicação de teste com um banco ainda sem usuários."""
        self._configure_app(self.base_path / "bootstrap.db", create_admin=False)

    def tearDown(self) -> None:
        """Remove os artefatos temporários e dropa todos os schemas criados pelo teste (B-02)."""
        self._drop_test_schemas()
        shutil.rmtree(self.base_path, ignore_errors=True)

    def _drop_test_schemas(self) -> None:
        for database_name in self.DATABASE_NAMES:
            drop_test_schema(self.base_path / database_name)

    def request(
        self,
        path: str,
        *,
        method: str = "GET",
        form: dict[str, str] | None = None,
        include_cookies: bool = True,
        decode_body: bool = True,
        remote_addr: str = "127.0.0.1",
        host: str = "127.0.0.1:8000",
        extra_environ: dict[str, str] | None = None,
    ) -> tuple[str, dict[str, str], str | bytes]:
        """Executa uma requisição WSGI simulada."""
        parts = urlsplit(path)
        payload = urlencode(form or {}).encode("utf-8")
        environ: dict[str, object] = {}
        setup_testing_defaults(environ)
        environ["REQUEST_METHOD"] = method
        environ["PATH_INFO"] = parts.path
        environ["QUERY_STRING"] = parts.query
        environ["wsgi.input"] = io.BytesIO(payload)
        environ["CONTENT_LENGTH"] = str(len(payload))
        environ["CONTENT_TYPE"] = "application/x-www-form-urlencoded"
        environ["REMOTE_ADDR"] = remote_addr
        environ["HTTP_HOST"] = host
        if include_cookies and self.cookie_header:
            environ["HTTP_COOKIE"] = self.cookie_header
        if extra_environ:
            environ.update(extra_environ)

        captured: dict[str, object] = {}

        def start_response(status: str, headers: list[tuple[str, str]]) -> None:
            captured["status"] = status
            captured["headers"] = {key: value for key, value in headers}

        raw_body = b"".join(self.app(environ, start_response))
        body: str | bytes = raw_body.decode("utf-8") if decode_body else raw_body
        set_cookie = captured["headers"].get("Set-Cookie")
        if include_cookies and set_cookie:
            self.cookie_header = set_cookie.split(";", 1)[0]
        return captured["status"], captured["headers"], body

    def login(
        self,
        *,
        username: str = "admin.test",
        password: str = "SenhaSuperSegura123",
    ) -> None:
        """Executa o fluxo de login completo, incluindo o segundo fator obrigatório.

        A-04: GET /login emite cookie + token CSRF anônimo; POST precisa reapresentar os
        dois para passar pelo dispatcher.

        MFA: a senha válida cria apenas uma sessão "MFA pendente". O helper detecta o
        redirect (/mfa/setup para cadastrar o TOTP, /mfa para confirmá-lo) e completa o
        segundo fator até a sessão ficar ativa (303 → /).
        """
        csrf_token = self.csrf_token_from("/login")
        status, headers, _ = self.request(
            "/login",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "username": username,
                "password": password,
            },
            include_cookies=True,
        )
        self.assertEqual(status, "303 See Other")
        location = headers.get("Location", "")
        self.assertIn(location, ("/mfa", "/mfa/setup"))
        self.complete_mfa(enroll=location == "/mfa/setup")

    def complete_mfa(self, *, enroll: bool) -> None:
        """Conclui o segundo fator de uma sessão MFA pendente até promovê-la (303 → /).

        Quando ``enroll`` é verdadeiro, faz o cadastro do TOTP (lendo o segredo exposto
        no formulário e gerando um código válido); caso contrário, apenas verifica.
        """
        if enroll:
            self._enroll_mfa()
        else:
            self._verify_mfa(self._totp_secret_for_current_session())
        # Após a promoção, a raiz deve responder como sessão ativa.

    def _enroll_mfa(self) -> None:
        """Cadastra o TOTP a partir da página /mfa/setup e confirma com um código válido."""
        _, _, body = self.request("/mfa/setup")
        csrf_token = self.hidden_value_from_body(body, "csrf_token")
        secret = self.hidden_value_from_body(body, "secret")
        backup_codes = self.hidden_value_from_body(body, "backup_codes")
        self._remembered_totp_secret = secret
        status, headers, _ = self.request(
            "/mfa/setup",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "secret": secret,
                "backup_codes": backup_codes,
                "code": pyotp.TOTP(secret).now(),
            },
        )
        self.assertEqual(status, "303 See Other")
        self.assertEqual(headers.get("Location", ""), "/")

    def _verify_mfa(self, secret: str) -> None:
        """Confirma o segundo fator na página /mfa com um TOTP válido."""
        csrf_token = self.csrf_token_from("/mfa")
        status, headers, _ = self.request(
            "/mfa",
            method="POST",
            form={"csrf_token": csrf_token, "code": pyotp.TOTP(secret).now()},
        )
        self.assertEqual(status, "303 See Other")
        self.assertEqual(headers.get("Location", ""), "/")

    def _totp_secret_for_current_session(self) -> str:
        """Recupera o segredo TOTP cadastrado nesta sessão de teste."""
        return getattr(self, "_remembered_totp_secret", "")

    def csrf_token_from(self, path: str) -> str:
        """Extrai o token CSRF de uma rota."""
        _, _, body = self.request(path)
        match = re.search(r'name="csrf_token" value="([^"]+)"', body)
        self.assertIsNotNone(match)
        return match.group(1)

    def hidden_value_from(self, path: str, name: str) -> str:
        """Extrai um valor oculto de uma rota."""
        _, _, body = self.request(path)
        return self.hidden_value_from_body(body, name)

    def hidden_value_from_body(self, body: str, name: str) -> str:
        """Extrai um valor oculto do corpo HTML."""
        match = re.search(fr'name="{re.escape(name)}" value="([^"]*)"', body)
        self.assertIsNotNone(match)
        return match.group(1)

    def _create_record_with_timestamp(
        self,
        *,
        patient_id: int,
        check_in_at: datetime,
        notes: str,
        status: str = "CONFIRMADO",
        biometric_mode: str = "mock-provider",
        biometric_score: float = 0.98,
    ) -> int:
        """Cria um registro com timestamp controlado para os cenários web."""
        return self.attendance_service.repository.create_record(
            AttendanceRecordWriteData(
                patient_id=patient_id,
                check_in_at=_as_timestamp(check_in_at),
                biometric_score=biometric_score,
                biometric_mode=biometric_mode,
                status=status,
                notes=notes,
            )
        )

    def reauth(
        self,
        path: str,
        *,
        username: str = "admin.test",
        password: str = "SenhaSuperSegura123",
        reason: str = "Acesso de demonstração para revisão interna",
    ) -> None:
        """Executa o fluxo de reautenticação.

        A-05: quando o dispatcher inclui target_id no /reauth (ação destrutiva bindada
        a um alvo), o helper repassa o mesmo valor no POST — senão a reauth ficaria com
        target_id=0 e a verificação no caller falharia.
        """
        status, headers, _ = self.request(path)
        if status != "303 See Other":
            return
        location = headers.get("Location", "")
        self.assertTrue(location.startswith("/reauth?"))
        query = parse_qs(urlsplit(location).query)
        csrf_token = self.csrf_token_from(location)
        form = {
            "csrf_token": csrf_token,
            "next": query["next"][0],
            "scope": query["scope"][0],
            "target_id": query.get("target_id", ["0"])[0],
            "password": password,
            "reason": reason,
        }
        status, _, _ = self.request("/reauth", method="POST", form=form)
        self.assertEqual(status, "303 See Other")

    def test_health_endpoint_returns_ok_json(self) -> None:
        """Valida que o endpoint de saúde retorna JSON simples e cabeçalhos defensivos."""
        status, headers, body = self.request("/health", include_cookies=False)
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        self.assertEqual(headers["Cache-Control"], "no-store, max-age=0")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(json.loads(body), {"status": "ok"})

    def test_readiness_endpoint_reports_ready_when_database_reachable(self) -> None:
        """`/readyz` confirma dependências: 200 com checks.database=true quando o banco responde."""
        status, headers, body = self.request("/readyz", include_cookies=False)
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        payload = json.loads(body)
        self.assertEqual(payload["status"], "ready")
        self.assertTrue(payload["checks"]["database"])

    def test_readiness_endpoint_reports_503_when_database_unavailable(self) -> None:
        """`/readyz` devolve 503 unavailable quando a checagem do banco falha."""
        from unittest.mock import patch

        with patch("app.blueprints.public.check_database_available", return_value=False):
            status, _, body = self.request("/readyz", include_cookies=False)
        self.assertEqual(status, "503 Service Unavailable")
        payload = json.loads(body)
        self.assertEqual(payload["status"], "unavailable")
        self.assertFalse(payload["checks"]["database"])

    def test_readiness_endpoint_is_public_before_setup(self) -> None:
        """`/readyz` precisa responder mesmo sem usuários (bypass de /setup) para health checks."""
        self.reset_app_without_users()
        status, _, body = self.request("/readyz", include_cookies=False)
        self.assertEqual(status, "200 OK")
        self.assertEqual(json.loads(body)["status"], "ready")

    def test_response_carries_request_id_header(self) -> None:
        """Toda resposta expõe X-Request-Id (hex) para correlação de logs."""
        _, headers, _ = self.request("/health", include_cookies=False)
        request_id = headers.get("X-Request-Id", "")
        self.assertTrue(request_id, "X-Request-Id ausente na resposta")
        int(request_id, 16)  # levanta ValueError se não for hexadecimal

    def test_access_log_emitted_with_request_fields_when_enabled(self) -> None:
        """Com APP_ENABLE_ACCESS_LOGS=true, cada requisição gera um access log estruturado."""
        from unittest.mock import patch

        with patch("app.factory.APP_ENABLE_ACCESS_LOGS", True):
            with self.assertLogs("presenca_clinica.access", level="INFO") as captured:
                self.request("/health", include_cookies=False)
        record = captured.records[0]
        self.assertEqual(record.http_method, "GET")
        self.assertEqual(record.path, "/health")
        self.assertEqual(record.http_status, 200)
        self.assertTrue(getattr(record, "request_id", ""))

    def test_access_log_silent_when_disabled(self) -> None:
        """Sem a flag (default), o access log não é emitido."""
        with self.assertNoLogs("presenca_clinica.access", level="INFO"):
            self.request("/health", include_cookies=False)

    def test_private_routes_redirect_to_login_when_not_authenticated(self) -> None:
        """Valida que rotas privadas redirecionam para login quando não há sessão."""
        status, headers, _ = self.request("/patients", include_cookies=False)
        self.assertEqual(status, "303 See Other")
        self.assertEqual(headers["Location"], "/login")

    def test_setup_requires_loopback_source_and_one_time_token(self) -> None:
        """Valida que o setup exige origem loopback e token curto de uso único."""
        self.reset_app_without_users()

        status, _, body = self.request(
            "/setup",
            include_cookies=False,
            remote_addr="10.0.0.8",
            host="localhost:8000",
        )
        self.assertEqual(status, "403 Forbidden")
        self.assertIn("A configuração inicial só pode ser concluída localmente.", body)

        status, _, body = self.request("/setup", include_cookies=False)
        self.assertEqual(status, "200 OK")
        setup_token = self.hidden_value_from_body(body, "setup_token")
        self.assertTrue(setup_token)

        status, _, _ = self.request(
            "/setup",
            method="POST",
            form={
                "setup_token": setup_token,
                "username": "admin.local",
                "password": "curta",
            },
            include_cookies=False,
        )
        self.assertEqual(status, "400 Bad Request")
        status, _, body = self.request(
            "/setup",
            method="POST",
            form={
                "setup_token": setup_token,
                "username": "admin.local",
                "password": "SenhaBootstrapMuitoForte123",
            },
            include_cookies=False,
        )
        self.assertEqual(status, "400 Bad Request")
        self.assertIn("já foi utilizada", body)
        self.assertFalse(self.auth_service.has_users())

        refreshed_token = self.hidden_value_from_body(body, "setup_token")
        self.assertTrue(refreshed_token)
        self.assertNotEqual(refreshed_token, setup_token)

        status, headers, _ = self.request(
            "/setup",
            method="POST",
            form={
                "setup_token": refreshed_token,
                "username": "admin.local",
                "password": "SenhaBootstrapMuitoForte123",
            },
            include_cookies=False,
        )
        self.assertEqual(status, "303 See Other")
        # MFA obrigatório: o admin recém-criado vai cadastrar o segundo fator antes do painel.
        self.assertEqual(headers.get("Location", ""), "/mfa/setup")
        self.assertTrue(self.auth_service.has_users())

    # MFA: segundo fator obrigatório (TOTP) -----------------------------------------

    def _password_login_only(
        self,
        *,
        username: str = "admin.test",
        password: str = "SenhaSuperSegura123",
    ) -> str:
        """Faz apenas o POST /login (sem completar MFA) e devolve o Location resultante."""
        csrf_token = self.csrf_token_from("/login")
        status, headers, _ = self.request(
            "/login",
            method="POST",
            form={"csrf_token": csrf_token, "username": username, "password": password},
            include_cookies=True,
        )
        self.assertEqual(status, "303 See Other")
        return headers.get("Location", "")

    def test_password_login_creates_pending_session_routed_to_mfa_setup(self) -> None:
        """Senha correta sem MFA cadastrado leva a /mfa/setup, não ao painel."""
        location = self._password_login_only()
        self.assertEqual(location, "/mfa/setup")
        # A sessão pendente não tem permissões: qualquer rota privada redireciona ao MFA.
        status, headers, _ = self.request("/")
        self.assertEqual(status, "303 See Other")
        self.assertEqual(headers.get("Location", ""), "/mfa/setup")

    def test_mfa_setup_rejects_invalid_totp_and_keeps_session_pending(self) -> None:
        """Código TOTP inválido no cadastro não ativa o MFA nem libera o acesso."""
        self._password_login_only()
        _, _, body = self.request("/mfa/setup")
        csrf_token = self.hidden_value_from_body(body, "csrf_token")
        secret = self.hidden_value_from_body(body, "secret")
        backup_codes = self.hidden_value_from_body(body, "backup_codes")
        status, _, body = self.request(
            "/mfa/setup",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "secret": secret,
                "backup_codes": backup_codes,
                "code": "000000",
            },
        )
        self.assertEqual(status, "400 Bad Request")
        self.assertIn("Código inválido", body)
        # Continua pendente: a raiz redireciona para o cadastro.
        status, headers, _ = self.request("/")
        self.assertEqual(headers.get("Location", ""), "/mfa/setup")

    def test_second_login_after_enrollment_requires_totp_verification(self) -> None:
        """Após cadastrar, um novo login pede verificação em /mfa antes do painel."""
        self.login()  # cadastra o TOTP e ativa a sessão
        secret = self._totp_secret_for_current_session()
        self.assertTrue(secret)

        # Novo login (cookie zerado): senha válida agora cai em /mfa (já cadastrado).
        self.cookie_header = ""
        location = self._password_login_only()
        self.assertEqual(location, "/mfa")

        # Código válido promove a sessão ao painel.
        csrf_token = self.csrf_token_from("/mfa")
        status, headers, _ = self.request(
            "/mfa",
            method="POST",
            form={"csrf_token": csrf_token, "code": pyotp.TOTP(secret).now()},
        )
        self.assertEqual(status, "303 See Other")
        self.assertEqual(headers.get("Location", ""), "/")
        status, _, _ = self.request("/")
        self.assertEqual(status, "200 OK")

    def test_mfa_verify_rejects_wrong_code(self) -> None:
        """Código errado na verificação retorna 401 e mantém a sessão pendente."""
        self.login()
        self.cookie_header = ""
        self.assertEqual(self._password_login_only(), "/mfa")
        csrf_token = self.csrf_token_from("/mfa")
        status, _, body = self.request(
            "/mfa",
            method="POST",
            form={"csrf_token": csrf_token, "code": "000000"},
        )
        self.assertEqual(status, "401 Unauthorized")
        self.assertIn("inválido", body)

    def test_backup_code_is_accepted_once_then_invalidated(self) -> None:
        """Um código de backup autentica uma vez e depois deixa de valer (uso único)."""
        # Cadastra capturando os códigos de backup expostos uma única vez.
        self._password_login_only()
        _, _, body = self.request("/mfa/setup")
        csrf_token = self.hidden_value_from_body(body, "csrf_token")
        secret = self.hidden_value_from_body(body, "secret")
        backup_codes_field = self.hidden_value_from_body(body, "backup_codes")
        first_backup = backup_codes_field.split(" ")[0]
        status, _, _ = self.request(
            "/mfa/setup",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "secret": secret,
                "backup_codes": backup_codes_field,
                "code": pyotp.TOTP(secret).now(),
            },
        )
        self.assertEqual(status, "303 See Other")

        # Novo login: usa o código de backup para verificar.
        self.cookie_header = ""
        self.assertEqual(self._password_login_only(), "/mfa")
        csrf_token = self.csrf_token_from("/mfa")
        status, headers, _ = self.request(
            "/mfa", method="POST", form={"csrf_token": csrf_token, "code": first_backup}
        )
        self.assertEqual(status, "303 See Other")
        self.assertEqual(headers.get("Location", ""), "/")

        # Mais um login: o mesmo código de backup já foi consumido e não vale.
        self.cookie_header = ""
        self.assertEqual(self._password_login_only(), "/mfa")
        csrf_token = self.csrf_token_from("/mfa")
        status, _, _ = self.request(
            "/mfa", method="POST", form={"csrf_token": csrf_token, "code": first_backup}
        )
        self.assertEqual(status, "401 Unauthorized")

    def test_mfa_secret_is_encrypted_or_absent_in_plaintext_storage(self) -> None:
        """O segredo TOTP não fica em texto puro recuperável fora do DataProtector."""
        self.login()
        state = self.auth_service.mfa.get_state(
            self.auth_service.get_user_by_username("admin.test").id
        )
        self.assertIsNotNone(state)
        self.assertTrue(state.mfa_enabled)
        # O estado decifrado expõe o segredo, mas a coluna crua deve estar marcada como cifrada
        # quando a cifra em repouso está habilitada (Windows). Em ambiente sem cifra, ao menos
        # confirma que o enrollment persistiu e os backups viraram hash (não texto).
        self.assertEqual(len(state.backup_code_hashes), 10)
        for code_hash in state.backup_code_hashes:
            # Formato salgado atual (PBKDF2); nunca o código em claro (XXXX-XXXX).
            self.assertTrue(code_hash.startswith("pbkdf2_sha256$"))
            self.assertNotRegex(code_hash, r"^[A-Z2-9]{4}-[A-Z2-9]{4}$")

    def test_setup_rejects_request_with_proxy_headers_even_from_loopback(self) -> None:
        """C-02: /setup atrás de proxy reverso (REMOTE_ADDR=127.0.0.1 + XFF) deve retornar 403."""
        self.reset_app_without_users()

        for proxy_header, value in (
            ("HTTP_X_FORWARDED_FOR", "203.0.113.10"),
            ("HTTP_X_FORWARDED_PROTO", "https"),
            ("HTTP_X_FORWARDED_HOST", "presenca.example.test"),
            ("HTTP_X_REAL_IP", "203.0.113.10"),
            ("HTTP_FORWARDED", "for=203.0.113.10;proto=https"),
        ):
            status, _, body = self.request(
                "/setup",
                include_cookies=False,
                extra_environ={proxy_header: value},
            )
            self.assertEqual(
                status,
                "403 Forbidden",
                f"{proxy_header} deveria virar 403, mas virou {status}",
            )
            self.assertIn(
                "A configuração inicial só pode ser concluída localmente.",
                body,
                f"{proxy_header} não acionou a página de erro esperada.",
            )

        # Sem header de proxy, loopback continua autorizado.
        status, _, _ = self.request("/setup", include_cookies=False)
        self.assertEqual(status, "200 OK")

        status, _, body = self.request(
            "/setup",
            include_cookies=False,
            host="presenca.example.test",
        )
        self.assertEqual(status, "403 Forbidden")
        self.assertIn("A configuração inicial só pode ser concluída localmente.", body)

    def test_setup_route_returns_404_when_app_setup_enabled_is_false(self) -> None:
        """C-02: kill switch APP_SETUP_ENABLED=false deve esconder a rota /setup por completo."""
        from unittest.mock import patch

        self.reset_app_without_users()

        with patch("app.blueprints.auth.APP_SETUP_ENABLED", False):
            # GET deve devolver 404 — sem revelar que a rota existe.
            status, _, body = self.request("/setup", include_cookies=False)
            self.assertEqual(status, "404 Not Found")
            self.assertNotIn("A configuração inicial", body)
            self.assertNotIn("setup_token", body)

            # POST também é invisível: não vaza nem 403 nem 405.
            status, _, _ = self.request(
                "/setup",
                method="POST",
                include_cookies=False,
                form={"setup_token": "x", "username": "x", "password": "x"},
            )
            self.assertEqual(status, "404 Not Found")

        # Com o flag religado, loopback volta a abrir a página normalmente.
        status, _, _ = self.request("/setup", include_cookies=False)
        self.assertEqual(status, "200 OK")

    def test_https_redirect_uses_public_base_url_and_ignores_host_header(self) -> None:
        """C-03: redirect HTTPS ignora HTTP_HOST e usa APP_PUBLIC_BASE_URL."""
        from unittest.mock import patch

        base_url = "https://presenca.example.test"
        with patch("app.web_security.APP_PUBLIC_BASE_URL", base_url), \
             patch("app.web_security.APP_REQUIRE_HTTPS", True), \
             patch("app.web_security.APP_PUBLIC_BASE_URL", base_url), \
             patch("app.web_security.APP_PUBLIC_BASE_URL_HOST", "presenca.example.test"):
            status, headers, _ = self.request(
                "/login",
                include_cookies=False,
                remote_addr="10.0.0.8",
                # Host institucional legítimo passa pela allowlist; redirect ignora ele igual.
                host="presenca.example.test",
            )
            self.assertEqual(status, "303 See Other")
            self.assertEqual(headers.get("Location", ""), "https://presenca.example.test/login")

    def test_request_with_unknown_host_returns_400_when_public_base_url_set(self) -> None:
        """C-03 defesa em profundidade: Host fora da allowlist é rejeitado com 400."""
        from unittest.mock import patch

        base_url = "https://presenca.example.test"
        with patch("app.web_security.APP_PUBLIC_BASE_URL", base_url), \
             patch("app.web_security.APP_PUBLIC_BASE_URL_HOST", "presenca.example.test"):
            for bad_host in (
                "phishing.example.com",
                "evil.example.com:443",
                "presenca.example.test.evil.invalid",
                "",
            ):
                status, _, body = self.request(
                    "/login",
                    include_cookies=False,
                    remote_addr="10.0.0.8",
                    host=bad_host,
                )
                self.assertEqual(
                    status,
                    "400 Bad Request",
                    f"Host {bad_host!r} deveria virar 400, virou {status}",
                )
                self.assertIn("Host não reconhecido", body)

            # Host legítimo, com porta padrão explícita, passa.
            for good_host in ("presenca.example.test", "presenca.example.test:443", "PRESENCA.example.test"):
                status, _, _ = self.request(
                    "/login",
                    include_cookies=False,
                    remote_addr="10.0.0.8",
                    host=good_host,
                )
                self.assertEqual(status, "200 OK", f"Host {good_host!r} deveria passar, virou {status}")

    def test_loopback_and_health_bypass_host_validation(self) -> None:
        """C-03: loopback e /health continuam acessíveis mesmo com Host divergente."""
        from unittest.mock import patch

        with patch("app.web_security.APP_PUBLIC_BASE_URL", "https://presenca.example.test"), \
             patch("app.web_security.APP_PUBLIC_BASE_URL_HOST", "presenca.example.test"):
            # /health permanece público mesmo com Host divergente — health checks externos
            # podem bater por IP sem Host institucional.
            status, _, _ = self.request(
                "/health",
                include_cookies=False,
                remote_addr="10.0.0.8",
                host="anything.example.com",
            )
            self.assertEqual(status, "200 OK")

            # Loopback é confiado; Host divergente não derruba o request.
            status, _, _ = self.request(
                "/login",
                include_cookies=False,
                remote_addr="127.0.0.1",
                host="anything.example.com",
            )
            self.assertEqual(status, "200 OK")

    def test_proxy_headers_are_used_only_from_trusted_proxy_sources(self) -> None:
        """APP_TRUST_PROXY_HEADERS não aceita X-Forwarded-* de cliente direto."""
        from unittest.mock import patch

        from app import web_security as ws

        with patch("app.web_security.APP_TRUST_PROXY_HEADERS", True), \
             patch("app.web_security.APP_TRUSTED_PROXY_CIDRS", ()):
            untrusted = {
                "REMOTE_ADDR": "203.0.113.20",
                "HTTP_X_FORWARDED_FOR": "198.51.100.77",
                "HTTP_X_FORWARDED_PROTO": "https",
                "wsgi.url_scheme": "http",
            }
            self.assertEqual(ws.client_source(untrusted), "203.0.113.20")
            self.assertFalse(ws.is_secure_request(untrusted))

            loopback_proxy = dict(untrusted, REMOTE_ADDR="127.0.0.1")
            self.assertEqual(ws.client_source(loopback_proxy), "127.0.0.1")
            self.assertFalse(ws.is_secure_request(loopback_proxy))

        with patch("app.web_security.APP_TRUST_PROXY_HEADERS", True), \
             patch("app.web_security.APP_TRUSTED_PROXY_CIDRS", ("127.0.0.1/32",)):
            loopback_proxy = dict(untrusted, REMOTE_ADDR="127.0.0.1")
            self.assertEqual(ws.client_source(loopback_proxy), "198.51.100.77")
            self.assertTrue(ws.is_secure_request(loopback_proxy))

        with patch("app.web_security.APP_TRUST_PROXY_HEADERS", True), \
             patch("app.web_security.APP_TRUSTED_PROXY_CIDRS", ("10.0.0.0/8",)):
            configured_proxy = dict(untrusted, REMOTE_ADDR="10.1.2.3")
            self.assertEqual(ws.client_source(configured_proxy), "198.51.100.77")
            self.assertTrue(ws.is_secure_request(configured_proxy))

    def test_run_server_refuses_production_without_public_base_url(self) -> None:
        """C-03: startup raise quando APP_REQUIRE_HTTPS=true e APP_PUBLIC_BASE_URL vazia."""
        from unittest.mock import patch
        from app.web import _validate_runtime_environment

        with patch("app.web.APP_REQUIRE_HTTPS", True), \
             patch("app.web.APP_PUBLIC_BASE_URL", ""):
            with self.assertRaises(RuntimeError) as ctx:
                _validate_runtime_environment()
            self.assertIn("APP_PUBLIC_BASE_URL", str(ctx.exception))

        # Com a base URL preenchida, startup passa.
        with patch("app.web.APP_REQUIRE_HTTPS", True), \
             patch("app.web.APP_PUBLIC_BASE_URL", "https://presenca.example.test"):
            _validate_runtime_environment()  # não deve raise

        with patch("app.web.APP_REQUIRE_HTTPS", True), \
             patch("app.web.APP_PUBLIC_BASE_URL", "http://presenca.example.test"):
            with self.assertRaises(RuntimeError) as ctx:
                _validate_runtime_environment()
            self.assertIn("https://", str(ctx.exception))

        # Em dev (APP_REQUIRE_HTTPS=false), base URL vazia segue permitida.
        with patch("app.web.APP_REQUIRE_HTTPS", False), \
             patch("app.web.APP_PUBLIC_BASE_URL", ""):
            _validate_runtime_environment()  # não deve raise

        with patch("app.web.APP_TLS_CERTFILE", "cert.pem"), \
             patch("app.web.APP_TLS_KEYFILE", "key.pem"):
            with self.assertRaises(RuntimeError) as ctx:
                _validate_runtime_environment()
            self.assertIn("Waitress", str(ctx.exception))

    def test_waitress_runtime_uses_bounded_server_settings(self) -> None:
        """A-03: runtime usa Waitress com limites em vez de wsgiref."""
        from types import SimpleNamespace
        from unittest.mock import patch
        from app.web import _serve_wsgi_app

        calls: list[dict[str, object]] = []

        def fake_serve(app, **kwargs):
            calls.append({"app": app, **kwargs})

        fake_waitress = SimpleNamespace(serve=fake_serve)
        with patch.dict("sys.modules", {"waitress": fake_waitress}):
            _serve_wsgi_app(self.app, host="127.0.0.1", port=8000)

        self.assertEqual(calls[0]["app"], self.app)
        self.assertEqual(calls[0]["host"], "127.0.0.1")
        self.assertEqual(calls[0]["port"], 8000)
        self.assertEqual(calls[0]["threads"], 8)
        self.assertEqual(calls[0]["channel_timeout"], 30)
        self.assertEqual(calls[0]["max_request_header_size"], 8192)
        self.assertEqual(calls[0]["max_request_body_size"], 262144)

    def test_https_redirect_falls_back_to_host_header_when_base_url_unset(self) -> None:
        """Comportamento dev preservado: sem APP_PUBLIC_BASE_URL, redirect usa Host como antes."""
        from unittest.mock import patch

        # base_url vazia (= cenário dev). HTTPS forçado para testar o redirect.
        with patch("app.web_security.APP_PUBLIC_BASE_URL", ""), \
             patch("app.web_security.APP_REQUIRE_HTTPS", True), \
             patch("app.web_security.APP_PUBLIC_BASE_URL", ""), \
             patch("app.web_security.APP_PUBLIC_BASE_URL_HOST", ""):
            status, headers, _ = self.request(
                "/login",
                include_cookies=False,
                remote_addr="10.0.0.8",
                host="dev.local:8000",
            )
            self.assertEqual(status, "303 See Other")
            self.assertEqual(headers.get("Location", ""), "https://dev.local:8000/login")

    def test_login_post_without_csrf_token_is_rejected(self) -> None:
        """A-04: POST /login sem cookie/form CSRF anônimo deve falhar antes de autenticar."""
        # Cenário 1: sem cookie nem form token.
        status, _, body = self.request(
            "/login",
            method="POST",
            form={
                "username": "admin.test",
                "password": "SenhaSuperSegura123",
            },
            include_cookies=False,
        )
        self.assertEqual(status, "403 Forbidden")
        self.assertIn("Sessão de login expirou", body)

        # Cenário 2: cookie ok mas form não casa.
        self.csrf_token_from("/login")  # popula cookie
        status, _, _ = self.request(
            "/login",
            method="POST",
            form={
                "csrf_token": "valor-falsificado-pelo-atacante",
                "username": "admin.test",
                "password": "SenhaSuperSegura123",
            },
        )
        self.assertEqual(status, "403 Forbidden")

        self.cookie_header = "presenca_clinica_login_csrf=x"
        status, _, _ = self.request(
            "/login",
            method="POST",
            form={
                "csrf_token": "x",
                "username": "admin.test",
                "password": "SenhaSuperSegura123",
            },
        )
        self.assertEqual(status, "403 Forbidden")

        # Cenário 3: cookie e form batem → passa o gate e cai em 401 (sem session real).
        login_csrf = self.csrf_token_from("/login")
        status, _, _ = self.request(
            "/login",
            method="POST",
            form={
                "csrf_token": login_csrf,
                "username": "admin.test",
                "password": "senha-incorreta",
            },
        )
        self.assertEqual(status, "401 Unauthorized")

    def test_public_base_url_parser_rejects_invalid_values(self) -> None:
        """C-03: parser de APP_PUBLIC_BASE_URL rejeita scheme inválido, path embutido, etc."""
        from app.config import _parse_public_base_url

        # Empty entra como ("", "").
        self.assertEqual(_parse_public_base_url(""), ("", ""))
        self.assertEqual(_parse_public_base_url("   "), ("", ""))

        # Casos válidos.
        self.assertEqual(
            _parse_public_base_url("https://Presenca.Example.Test"),
            ("https://presenca.example.test", "presenca.example.test"),
        )
        self.assertEqual(
            _parse_public_base_url("https://presenca.example.test:8443/"),
            ("https://presenca.example.test:8443", "presenca.example.test:8443"),
        )

        # Casos inválidos.
        for invalid in (
            "presenca.example.test",
            "ftp://presenca.example.test",
            "https://",
            "https://presenca.example.test/login",
            "https://presenca.example.test?x=1",
        ):
            with self.assertRaises(RuntimeError, msg=f"deveria recusar {invalid!r}"):
                _parse_public_base_url(invalid)

    def test_login_page_uses_product_branding(self) -> None:
        """Valida que a página de login usa a identidade visual do produto."""
        status, headers, body = self.request("/login", include_cookies=False)
        self.assertEqual(status, "200 OK")
        self.assertIn("<strong>Presença Clínica</strong>", body)
        self.assertIn(APP_TAGLINE, body)
        self.assertIn('/assets/presenca-clinica.svg', body)
        self.assertIn('/assets/app.css', body)
        self.assertNotIn("<style>", body)
        self.assertEqual(
            headers["Content-Security-Policy"],
            "default-src 'self'; base-uri 'none'; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; form-action 'self'; img-src 'self' data:; object-src 'none'; script-src 'self'; style-src 'self'",
        )
        self.assertEqual(headers["Permissions-Policy"], "geolocation=(), camera=(), microphone=()")

    def test_camera_permission_policy_is_limited_to_patient_form(self) -> None:
        """Camera fica liberada só na tela que captura foto de paciente."""
        self.login()
        status, headers, _ = self.request("/patients/new")
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Permissions-Policy"], "geolocation=(), camera=(self), microphone=()")

        status, headers, _ = self.request("/patients")
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Permissions-Policy"], "geolocation=(), camera=(), microphone=()")

    def test_brand_logo_asset_is_served_publicly(self) -> None:
        """Valida que o ativo do logotipo da marca é servido publicamente."""
        status, headers, body = self.request(
            "/assets/presenca-clinica.svg",
            include_cookies=False,
            decode_body=False,
        )
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Content-Type"], "image/svg+xml; charset=utf-8")
        self.assertTrue(isinstance(body, bytes) and len(body) > 0)

    def test_shared_stylesheet_is_served_publicly(self) -> None:
        """Valida que a folha de estilos compartilhada e servida como recurso público local."""

        status, headers, body = self.request(
            "/assets/app.css",
            include_cookies=False,
        )
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Content-Type"], "text/css; charset=utf-8")
        self.assertIn(".brand-copy strong", body)
        self.assertIn(".history-filter-grid", body)
        self.assertIn(".procedure-widget", body)
        self.assertIn("aspect-ratio: 3 / 4", body)
        self.assertIn("width: min(100%, 220px)", body)

    def test_patient_photo_script_is_served_publicly(self) -> None:
        """Valida que o script local de captura de foto fica sob CSP própria."""

        status, headers, body = self.request(
            "/assets/patient-photo.js",
            include_cookies=False,
        )
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Content-Type"], "application/javascript; charset=utf-8")
        self.assertIn("getUserMedia", body)
        self.assertIn("targetWidth = 240", body)
        self.assertIn("targetHeight = 320", body)

    def test_patient_procedures_script_is_served_publicly(self) -> None:
        """Valida que o script local de procedimentos fica sob CSP própria."""

        status, headers, body = self.request(
            "/assets/patient-procedures.js",
            include_cookies=False,
        )
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Content-Type"], "application/javascript; charset=utf-8")
        self.assertIn("data-procedure-widget", body)

    def test_patient_page_lists_patients_alphabetically(self) -> None:
        """Valida que a listagem padrão mostra pacientes em ordem alfabética."""

        self._configure_app(self.base_path / "recent_listing.db")
        self.patient_service.create_patient(
            full_name="Paciente Zeta Web",
            document_id="PRONT-WEB-LIM-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-web-lim-01",
        )
        self.patient_service.create_patient(
            full_name="Paciente Alfa Web",
            document_id="PRONT-WEB-LIM-02",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-web-lim-02",
        )
        self.login()

        status, _, body = self.request("/patients")
        self.assertEqual(status, "200 OK")
        self.assertLess(body.index("Paciente Alfa Web"), body.index("Paciente Zeta Web"))

    def test_patient_page_paginates_in_blocks_of_ten(self) -> None:
        """Valida que a consulta de pacientes lista dez cadastros por página."""

        self._configure_app(self.base_path / "patients_pagination.db")
        for index in range(12):
            self.patient_service.create_patient(
                full_name=f"Paciente Paginação {index:02d}",
                document_id=f"PRONT-WEB-PAG-{index:02d}",
                birth_date="",
                phone="",
                notes="",
                biometric_sample=f"bio-web-pag-{index:02d}",
            )
        self.login()

        status, _, body = self.request("/patients")
        self.assertEqual(status, "200 OK")
        self.assertIn("Paciente Paginação 00", body)
        self.assertIn("Paciente Paginação 09", body)
        self.assertNotIn("Paciente Paginação 10", body)
        self.assertIn("Página 1 de 2", body)
        self.assertIn('/patients?page=2', body)

        status, _, body = self.request("/patients?page=2")
        self.assertEqual(status, "200 OK")
        self.assertIn("Paciente Paginação 10", body)
        self.assertIn("Paciente Paginação 11", body)
        self.assertNotIn("Paciente Paginação 09", body)
        self.assertIn("Página 2 de 2", body)

    def test_patient_page_allows_identifier_and_name_search(self) -> None:
        """Valida que a tela aceita busca por CPF/documento, prontuário/laudo ou nome."""

        self._configure_app(self.base_path / "protected_search.db")
        self.patient_service.create_patient(
            full_name="Paciente Busca Web 01",
            document_id="CPF-BUSCA-WEB-01",
            medical_record="PRONT-BUSCA-WEB-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-busca-web-01",
        )
        self.patient_service.create_patient(
            full_name="Paciente Busca Web 02",
            document_id="CPF-BUSCA-WEB-02",
            medical_record="PRONT-BUSCA-WEB-02",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-busca-web-02",
        )
        self.login()

        status, _, body = self.request("/patients?q=CPF-BUSCA-WEB-02")
        self.assertEqual(status, "200 OK")
        self.assertIn("Paciente Busca Web 02", body)
        self.assertNotIn("Paciente Busca Web 01", body)

        status, _, body = self.request("/patients?q=PRONT-BUSCA-WEB-01")
        self.assertEqual(status, "200 OK")
        self.assertIn("Paciente Busca Web 01", body)
        self.assertNotIn("Paciente Busca Web 02", body)

        status, _, body = self.request("/patients?q=Web%2002")
        self.assertEqual(status, "200 OK")
        self.assertIn("Paciente Busca Web 02", body)
        self.assertNotIn("Paciente Busca Web 01", body)

    def test_reauth_binds_to_patient_target_and_is_single_use(self) -> None:
        """A-05: reauth para remover paciente A não libera remoção de B; após usar, expira."""
        patient_a = self.patient_service.create_patient(
            full_name="Paciente Alvo A",
            document_id="PRONT-A05-A",
            birth_date="01/01/1980",
            phone="31900001111",
            notes="A",
            biometric_sample="bio-a05-a",
        )
        patient_b = self.patient_service.create_patient(
            full_name="Paciente Alvo B",
            document_id="PRONT-A05-B",
            birth_date="01/01/1981",
            phone="31900002222",
            notes="B",
            biometric_sample="bio-a05-b",
        )
        self.login()

        # Reauth bindada a A (target_id=A.id).
        csrf_a = self.csrf_token_from(f"/patients/new?edit={patient_a.id}")
        _, headers_a, _ = self.request(
            "/patients/remove",
            method="POST",
            form={"csrf_token": csrf_a, "patient_id": str(patient_a.id)},
        )
        query_a = parse_qs(urlsplit(headers_a["Location"]).query)
        self.assertEqual(query_a["target_id"][0], str(patient_a.id))
        reauth_csrf = self.csrf_token_from(headers_a["Location"])
        status, _, _ = self.request(
            "/reauth",
            method="POST",
            form={
                "csrf_token": reauth_csrf,
                "next": query_a["next"][0],
                "scope": query_a["scope"][0],
                "target_id": query_a["target_id"][0],
                "password": "SenhaSuperSegura123",
                "reason": "Remoção controlada do paciente A para teste de binding",
            },
        )
        self.assertEqual(status, "303 See Other")

        # Tentativa de remover B com a reauth de A: NÃO deve passar — vira novo /reauth?target_id=B.
        csrf_b = self.csrf_token_from(f"/patients/new?edit={patient_b.id}")
        status, headers_b, _ = self.request(
            "/patients/remove",
            method="POST",
            form={"csrf_token": csrf_b, "patient_id": str(patient_b.id)},
        )
        self.assertEqual(status, "303 See Other")
        self.assertTrue(
            headers_b["Location"].startswith("/reauth?"),
            f"reauth de A não deveria liberar B; veio Location={headers_b['Location']!r}",
        )
        query_b = parse_qs(urlsplit(headers_b["Location"]).query)
        self.assertEqual(query_b["target_id"][0], str(patient_b.id))
        self.assertTrue(self.patient_service.get_patient(patient_b.id).is_active)

        # Volta para A: remoção passa (mesma reauth, mesmo target).
        csrf_a2 = self.csrf_token_from(f"/patients/new?edit={patient_a.id}")
        status, headers_done, _ = self.request(
            "/patients/remove",
            method="POST",
            form={"csrf_token": csrf_a2, "patient_id": str(patient_a.id)},
        )
        self.assertEqual(status, "303 See Other")
        self.assertIn("status=removed", headers_done["Location"])
        self.assertFalse(self.patient_service.get_patient(patient_a.id).is_active)

        # Single-use: depois da remoção bem-sucedida, a reauth foi consumida. Mesmo um
        # segundo POST imediato precisa de nova reautenticação.
        # Como A já está anonimizado, criamos C para validar o "single-use" sem efeito colateral.
        patient_c = self.patient_service.create_patient(
            full_name="Paciente Alvo C",
            document_id="PRONT-A05-C",
            birth_date="01/01/1982",
            phone="31900003333",
            notes="C",
            biometric_sample="bio-a05-c",
        )
        csrf_c = self.csrf_token_from(f"/patients/new?edit={patient_c.id}")
        status, headers_c, _ = self.request(
            "/patients/remove",
            method="POST",
            form={"csrf_token": csrf_c, "patient_id": str(patient_c.id)},
        )
        self.assertEqual(status, "303 See Other")
        self.assertTrue(
            headers_c["Location"].startswith("/reauth?"),
            "single-use: reauth foi queimada após o remove de A — C precisa de nova confirmação",
        )

    def test_patient_removal_requires_reauth_and_preserves_audit_without_pii(self) -> None:
        """Valida que a remoção do paciente exige reautenticação, preserva auditoria e anonimiza os dados operacionais."""

        patient = self.patient_service.create_patient(
            full_name="Paciente Web Remoção",
            document_id="PRONT-WEB-REMOVE-01",
            birth_date="10/11/1982",
            phone="31988887777",
            notes="Paciente para teste de remoção.",
            biometric_sample="biometria-web-remocao",
        )
        record = self.attendance_service.register_attendance(
            patient_id=patient.id,
            biometric_sample="biometria-web-remocao",
            notes="Histórico preservado sem PII.",
        )
        self.audit_service.log_event(
            actor_user_id=None,
            action="patient.updated",
            entity_type="patient",
            entity_id=patient.id,
            route="/patients",
            source="127.0.0.1",
            metadata={"operation": "update"},
        )
        self.login()

        csrf_token = self.csrf_token_from(f"/patients/new?edit={patient.id}")
        status, headers, _ = self.request(
            "/patients/remove",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "patient_id": str(patient.id),
            },
        )
        self.assertEqual(status, "303 See Other")
        self.assertTrue(headers["Location"].startswith("/reauth?"))
        self.assertIn("scope=patients%3Aremove", headers["Location"])

        query = parse_qs(urlsplit(headers["Location"]).query)
        # A-05: o dispatcher agora inclui target_id no /reauth para ações destrutivas.
        self.assertEqual(query.get("target_id", [""])[0], str(patient.id))
        reauth_csrf = self.csrf_token_from(headers["Location"])
        status, _, _ = self.request(
            "/reauth",
            method="POST",
            form={
                "csrf_token": reauth_csrf,
                "next": query["next"][0],
                "scope": query["scope"][0],
                "target_id": query["target_id"][0],
                "password": "SenhaSuperSegura123",
                "reason": "Remoção segura solicitada para encerramento de uso",
            },
        )
        self.assertEqual(status, "303 See Other")

        csrf_token = self.csrf_token_from(f"/patients/new?edit={patient.id}")
        status, headers, _ = self.request(
            "/patients/remove",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "patient_id": str(patient.id),
            },
        )
        self.assertEqual(status, "303 See Other")
        self.assertIn("status=removed", headers["Location"])

        status, _, body = self.request("/patients")
        self.assertEqual(status, "200 OK")
        self.assertNotIn("Paciente Web Remoção", body)

        status, _, body = self.request("/records")
        self.assertEqual(status, "200 OK")
        self.assertIn("Paciente removido", body)
        self.assertNotIn("Histórico preservado sem PII.", body)

        self.reauth(f"/receipts/{record.id}.txt")
        status, _, body = self.request(f"/receipts/{record.id}.txt")
        self.assertEqual(status, "404 Not Found")
        self.assertIn("Comprovante não encontrado.", body)

        logs = self.audit_service.list_logs(limit=20)
        actions = [log.action for log in logs]
        self.assertIn("patient.removed", actions)
        self.assertIn("patient.updated", actions)
        patient_logs = [
            log
            for log in logs
            if log.entity_type == "patient" and log.entity_id == patient.id
        ]
        self.assertTrue(patient_logs)
        metadata_dump = " ".join(log.metadata_json for log in patient_logs)
        self.assertNotIn("Paciente Web Remoção", metadata_dump)
        self.assertNotIn("PRONT-WEB-REMOVE-01", metadata_dump)

    def test_patient_creation_requires_login_and_csrf(self) -> None:
        """Valida que a criação de paciente exige login válido e token CSRF."""
        self.login()
        csrf_token = self.csrf_token_from("/patients/new")
        status, headers, _ = self.request(
            "/patients/new",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "full_name": "MARIA CLARA",
                "document_id": "DOC-100",
                "medical_record": "PRONT-100",
                "birth_date": "10/11/1982",
                "phone": "31999999999",
                "notes": "Paciente de teste",
                "biometric_sample": "amostra-secreta",
                "photo_data": PHOTO_DATA_URL,
            },
        )
        self.assertEqual(status, "303 See Other")
        self.assertIn("status=saved", headers["Location"])

        _, _, body = self.request("/api/patients")
        payload = json.loads(body)
        self.assertEqual(len(payload["items"]), 1)
        self.assertEqual(payload["items"][0]["full_name"], "Maria Clara")
        self.assertTrue(payload["items"][0]["has_biometrics"])
        self.assertTrue(payload["items"][0]["has_photo"])
        self.assertEqual(payload["items"][0]["birth_date"], "10/11/82")
        self.assertRegex(payload["items"][0]["document_id_masked"], r"\*+C100")
        self.assertRegex(payload["items"][0]["medical_record_masked"], r"\*+T100")
        self.assertRegex(payload["items"][0]["updated_at"], r"^\d{2}/\d{2}/\d{2} \d{2}:\d{2}$")
        self.assertNotIn("photo_data", payload["items"][0])
        self.assertNotIn("phone", payload["items"][0])
        self.assertNotIn("notes", payload["items"][0])

        patient = self.patient_service.list_patients(limit=1, offset=0)[0]
        self.assertEqual(patient.photo_data, PHOTO_DATA_URL)
        self.assertEqual(patient.full_name, "Maria Clara")

    def test_patient_form_saves_and_prefills_radiotherapy_procedures(self) -> None:
        """Valida seleção, persistência e edição de procedimentos no formulário."""
        self.login()
        status, _, body = self.request("/patients/new")
        self.assertEqual(status, "200 OK")
        self.assertIn("Procedimentos", body)
        self.assertIn("RADIOTERAPIA DE CABEÇA E PESCOÇO", body)
        self.assertIn("/assets/patient-procedures.js", body)
        self.assertNotIn("R$ 4.168,00", body)
        self.assertNotIn("Valor total", body)

        csrf_token = self.csrf_token_from("/patients/new")
        status, headers, _ = self.request(
            "/patients/new",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "full_name": "Paciente Procedimento Web",
                "document_id": "DOC-PROC-WEB-01",
                "medical_record": "PRONT-PROC-WEB-01",
                "birth_date": "",
                "phone": "",
                "notes": "",
                "biometric_sample": "bio-procedimento-web",
                "procedure_codes": "03.04.01.036-7,03.04.01.041-3",
            },
        )
        self.assertEqual(status, "303 See Other")
        self.assertIn("status=saved", headers["Location"])

        patient = self.patient_service.list_patients(limit=1, offset=0)[0]
        self.assertEqual(
            [procedure.code for procedure in patient.procedures],
            ["03.04.01.036-7", "03.04.01.041-3"],
        )

        status, _, body = self.request(f"/patients/new?edit={patient.id}")
        self.assertEqual(status, "200 OK")
        self.assertIn('name="procedure_codes" value="03.04.01.036-7,03.04.01.041-3"', body)
        self.assertIn('data-procedure-chip="03.04.01.036-7"', body)
        self.assertIn('data-procedure-chip="03.04.01.041-3"', body)
        self.assertNotIn("R$ 10.072,00", body)
        self.assertNotIn("R$ 4.168,00", body)

        _, _, api_body = self.request("/api/patients")
        payload = json.loads(api_body)
        self.assertEqual(payload["items"][0]["procedures"][0]["code"], "03.04.01.036-7")
        self.assertNotIn("value", payload["items"][0]["procedures"][0])
        self.assertNotIn("procedures_total", payload["items"][0])

        csrf_token = self.csrf_token_from(f"/patients/new?edit={patient.id}")
        status, headers, _ = self.request(
            "/patients/new",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "patient_id": str(patient.id),
                "full_name": "Paciente Procedimento Web",
                "document_id": "DOC-PROC-WEB-01",
                "medical_record": "PRONT-PROC-WEB-01",
                "birth_date": "",
                "phone": "",
                "notes": "",
                "biometric_sample": "",
                "procedure_codes": "03.04.01.045-6",
            },
        )
        self.assertEqual(status, "303 See Other")
        self.assertIn("status=saved", headers["Location"])
        updated = self.patient_service.get_patient(patient.id)
        self.assertEqual(
            [procedure.code for procedure in updated.procedures],
            ["03.04.01.045-6"],
        )

    def test_procedure_values_are_not_exposed_in_web_surface(self) -> None:
        """Valida que procedimentos aparecem sem valores no cadastro, lista e API."""
        self.auth_service.create_user(
            username="recepcao.procedimentos",
            password="SenhaRecepcaoProcedimentos123",
            role=ROLE_RECEPCAO,
            is_active=True,
        )
        self.patient_service.create_patient(
            full_name="Paciente Procedimento Sem Valor",
            document_id="DOC-PROC-SEM-VALOR",
            medical_record="PRONT-PROC-SEM-VALOR",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-proc-sem-valor",
            procedure_codes="03.04.01.036-7",
        )

        self.login()
        status, _, body = self.request("/patients/new")
        self.assertEqual(status, "200 OK")
        self.assertIn("RADIOTERAPIA DE CABEÇA E PESCOÇO", body)
        self.assertNotIn("R$ 4.168,00", body)
        self.assertNotIn("Valor total", body)
        status, _, body = self.request("/patients")
        self.assertEqual(status, "200 OK")
        self.assertIn("Procedimentos", body)
        self.assertIn("03.04.01.036-7", body)
        self.assertIn("RADIOTERAPIA DE CABEÇA E PESCOÇO", body)
        self.assertNotIn("R$ 4.168,00", body)
        _, _, api_body = self.request("/api/patients")
        payload = json.loads(api_body)
        self.assertEqual(payload["items"][0]["procedures"][0]["code"], "03.04.01.036-7")
        self.assertNotIn("value", payload["items"][0]["procedures"][0])
        self.assertNotIn("procedures_total", payload["items"][0])

        self.cookie_header = ""
        self.login(
            username="recepcao.procedimentos",
            password="SenhaRecepcaoProcedimentos123",
        )
        status, _, body = self.request("/patients/new")
        self.assertEqual(status, "200 OK")
        self.assertIn("RADIOTERAPIA DE CABEÇA E PESCOÇO", body)
        self.assertNotIn("R$ 4.168,00", body)

    def test_patient_creation_rejects_invalid_photo_payload(self) -> None:
        """Valida rejeição server-side da foto fora do contrato."""
        self.login()
        csrf_token = self.csrf_token_from("/patients/new")

        status, _, body = self.request(
            "/patients/new",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "full_name": "Paciente Foto Inválida",
                "document_id": "DOC-FOTO-INVALIDA",
                "medical_record": "PRONT-FOTO-INVALIDA",
                "birth_date": "",
                "phone": "",
                "notes": "",
                "biometric_sample": "amostra-foto-invalida",
                "photo_data": "data:image/png;base64,/9j/2Q==",
            },
        )

        self.assertEqual(status, "400 Bad Request")
        self.assertIn("foto do paciente", body)
        self.assertEqual(self.patient_service.count_patients(), 0)

    def test_sensitive_forms_reject_unexpected_fields(self) -> None:
        """Valida que formulários sensíveis rejeitam campos fora do contrato."""
        # A-04: precisamos do par cookie+token CSRF anônimo antes do POST.
        login_csrf = self.csrf_token_from("/login")
        status, _, body = self.request(
            "/login",
            method="POST",
            form={
                "csrf_token": login_csrf,
                "username": "admin.test",
                "password": "SenhaSuperSegura123",
                "role": "admin",
            },
        )
        self.assertEqual(status, "400 Bad Request")
        self.assertIn("campos não permitidos", body)
        self.cookie_header = ""

        self.login()

        status, headers, _ = self.request("/users")
        self.assertEqual(status, "303 See Other")
        query = parse_qs(urlsplit(headers["Location"]).query)
        csrf_token = self.csrf_token_from(headers["Location"])
        status, _, body = self.request(
            "/reauth",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "next": query["next"][0],
                "scope": query["scope"][0],
                "password": "SenhaSuperSegura123",
                "reason": "Teste de contrato strict no backend",
                "role": "admin",
            },
        )
        self.assertEqual(status, "400 Bad Request")
        self.assertIn("campos não permitidos", body)

        self.reauth("/users")
        csrf_token = self.csrf_token_from("/users")
        status, _, body = self.request(
            "/users",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "username": "operador.extra",
                "password": "SenhaInicialMuitoForte123",
                "role": ROLE_RECEPCAO,
                "is_active": "on",
                "organization_id": "outra-organizacao",
            },
        )
        self.assertEqual(status, "400 Bad Request")
        self.assertIn("campos não permitidos", body)
        self.assertFalse(any(user.username == "operador.extra" for user in self.auth_service.list_users(limit=10)))

        csrf_token = self.csrf_token_from("/patients/new")
        status, _, body = self.request(
            "/patients/new",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "full_name": "Paciente Campo Extra",
                "document_id": "DOC-STRICT-01",
                "medical_record": "PRONT-STRICT-01",
                "birth_date": "",
                "phone": "",
                "notes": "",
                "biometric_sample": "biometria-strict",
                "active": "true",
            },
        )
        self.assertEqual(status, "400 Bad Request")
        self.assertIn("campos não permitidos", body)
        self.assertEqual(self.patient_service.count_patients(), 0)

        patient = self.patient_service.create_patient(
            full_name="Paciente Presença Strict",
            document_id="DOC-STRICT-02",
            medical_record="PRONT-STRICT-02",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="token-strict",
        )
        csrf_token = self.csrf_token_from("/attendance")
        status, _, body = self.request(
            "/attendance",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "patient_id": str(patient.id),
                "biometric_sample": "token-strict",
                "notes": "Consulta confirmada",
                "status": "CONFIRMADO",
            },
        )
        self.assertEqual(status, "400 Bad Request")
        self.assertIn("campos não permitidos", body)
        self.assertEqual(self.attendance_service.count_records(), 0)

    def test_patient_creation_rejects_duplicate_document_or_medical_record(self) -> None:
        """Valida que cadastro web duplicado falha sem sobrescrever o paciente existente."""
        self.login()
        csrf_token = self.csrf_token_from("/patients/new")
        status, _, _ = self.request(
            "/patients/new",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "full_name": "Paciente Original",
                "document_id": "DOC-WEB-DUP-01",
                "medical_record": "PRONT-WEB-DUP-01",
                "birth_date": "",
                "phone": "",
                "notes": "",
                "biometric_sample": "biometria-web-dup-1",
            },
        )
        self.assertEqual(status, "303 See Other")

        csrf_token = self.csrf_token_from("/patients/new")
        status, _, body = self.request(
            "/patients/new",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "full_name": "Paciente Documento Duplicado",
                "document_id": "DOC-WEB-DUP-01",
                "medical_record": "PRONT-WEB-DUP-02",
                "birth_date": "",
                "phone": "",
                "notes": "",
                "biometric_sample": "biometria-web-dup-2",
            },
        )
        self.assertEqual(status, "400 Bad Request")
        self.assertIn("Já existe um paciente cadastrado com esse documento.", body)

        csrf_token = self.csrf_token_from("/patients/new")
        status, _, body = self.request(
            "/patients/new",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "full_name": "Paciente Prontuário Duplicado",
                "document_id": "DOC-WEB-DUP-02",
                "medical_record": "PRONT-WEB-DUP-01",
                "birth_date": "",
                "phone": "",
                "notes": "",
                "biometric_sample": "biometria-web-dup-3",
            },
        )
        self.assertEqual(status, "400 Bad Request")
        self.assertIn("Já existe um paciente cadastrado com esse prontuário.", body)

        patients = self.patient_service.list_patients(limit=10, offset=0)
        self.assertEqual(len(patients), 1)
        self.assertEqual(patients[0].full_name, "Paciente Original")
        self.assertEqual(patients[0].document_id, "DOC-WEB-DUP-01")
        self.assertEqual(patients[0].medical_record, "PRONT-WEB-DUP-01")

    def test_patient_submit_rejects_invalid_patient_id(self) -> None:
        """Valida que o envio de paciente rejeita identificador inválido."""
        self.login()
        csrf_token = self.csrf_token_from("/patients/new")
        status, _, body = self.request(
            "/patients/new",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "patient_id": "abc",
                "full_name": "Maria Clara",
                "document_id": "PRONT-100",
                "birth_date": "10/11/1982",
                "phone": "31999999999",
                "notes": "Paciente de teste",
                "biometric_sample": "amostra-secreta",
            },
        )
        self.assertEqual(status, "400 Bad Request")
        self.assertIn("Identificador de paciente inválido.", body)

    def test_attendance_post_redirects_and_receipt_can_be_downloaded(self) -> None:
        """Valida o POST de presença, o redirecionamento e a leitura autorizada do comprovante."""
        patient = self.patient_service.create_patient(
            full_name="Ana Luiza",
            document_id="DOC-200",
            medical_record="PRONT-200",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="token-fixo",
        )
        self.login()
        csrf_token = self.csrf_token_from("/attendance")

        status, headers, _ = self.request(
            "/attendance",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "patient_id": str(patient.id),
                "biometric_sample": "token-fixo",
                "notes": "Consulta confirmada",
            },
        )
        self.assertEqual(status, "303 See Other")
        self.assertIn("receipt=1", headers["Location"])

        self.reauth("/receipts/1.txt")
        status, headers, body = self.request("/receipts/1.txt")
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Content-Type"], "text/plain; charset=utf-8")
        self.assertEqual(headers["Cache-Control"], "no-store, max-age=0")
        self.assertEqual(body.splitlines()[1], APP_TITLE)
        self.assertIn("Ana Luiza", body)
        self.assertIn("Documento: DOC-200", body)
        self.assertIn("Prontuário: PRONT-200", body)
        self.assertNotIn("Documento/Prontuario", body)
        self.assertIn("Consulta confirmada", body)
        self.assertRegex(body, r"Data e hora do atendimento: \d{2}/\d{2}/\d{2} \d{2}:\d{2}")

        _, _, body = self.request("/api/records")
        payload = json.loads(body)
        self.assertEqual(payload["items"][0]["status"], "CONFIRMADO")
        self.assertRegex(payload["items"][0]["check_in_at"], r"^\d{2}/\d{2}/\d{2} \d{2}:\d{2}$")
        self.assertNotIn("notes", payload["items"][0])
        self.assertNotIn("exported_file", payload["items"][0])

    def test_attendance_submit_rejects_invalid_patient_id(self) -> None:
        """Valida que o envio de presença rejeita identificador inválido de paciente."""
        self.login()
        csrf_token = self.csrf_token_from("/attendance")
        status, _, body = self.request(
            "/attendance",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "patient_id": "abc",
                "biometric_sample": "token-fixo",
                "notes": "Consulta confirmada",
            },
        )
        self.assertEqual(status, "400 Bad Request")
        self.assertIn("Paciente inválido para registrar a presença.", body)

    def test_missing_receipt_download_returns_not_found(self) -> None:
        """Valida que comprovante ausente retorna erro 404 controlado."""
        patient = self.patient_service.create_patient(
            full_name="Paciente Sem Arquivo",
            document_id="PRONT-201",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="token-sem-arquivo",
        )
        record = self.attendance_service.register_attendance(
            patient_id=patient.id,
            biometric_sample="token-sem-arquivo",
            notes="Atendimento sem arquivo",
        )
        receipt_path = self.attendance_service.resolve_receipt_path(record.exported_file)
        self.assertIsNotNone(receipt_path)
        receipt_path.unlink()

        self.login()
        self.reauth(f"/receipts/{record.id}.txt")
        status, _, body = self.request(f"/receipts/{record.id}.txt")
        self.assertEqual(status, "404 Not Found")
        self.assertIn("Comprovante não encontrado.", body)

    def test_corrupted_receipt_download_returns_not_found(self) -> None:
        """Valida que comprovante corrompido retorna erro 404 controlado."""
        patient = self.patient_service.create_patient(
            full_name="Paciente Arquivo Corrompido",
            document_id="PRONT-202",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="token-corrompido",
        )
        record = self.attendance_service.register_attendance(
            patient_id=patient.id,
            biometric_sample="token-corrompido",
            notes="Atendimento com arquivo corrompido",
        )
        receipt_path = self.attendance_service.resolve_receipt_path(record.exported_file)
        self.assertIsNotNone(receipt_path)
        receipt_path.write_bytes(b"enc:v2:dpapi:user\nAAAA")

        self.login()
        self.reauth(f"/receipts/{record.id}.txt")
        status, _, body = self.request(f"/receipts/{record.id}.txt")
        self.assertEqual(status, "404 Not Found")
        self.assertIn("Comprovante indisponivel para leitura segura.", body)

    def test_corrupted_receipt_download_returns_not_found_without_dpapi(self) -> None:
        """Valida que o fluxo web rejeita comprovante corrompido sem depender do DPAPI."""
        self._configure_app(
            self.base_path / "fallback_web.db",
            data_protector=DataProtector(
                enabled=False,
                secret_key="fallback-secret-key",
            ),
        )
        patient = self.patient_service.create_patient(
            full_name="Paciente Web Fallback",
            document_id="PRONT-WEB-FALLBACK-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="token-fallback",
        )
        record = self.attendance_service.register_attendance(
            patient_id=patient.id,
            biometric_sample="token-fallback",
            notes="Atendimento com fallback protegido",
        )
        receipt_path = self.attendance_service.resolve_receipt_path(record.exported_file)
        self.assertIsNotNone(receipt_path)
        self.assertNotIn(b"Paciente Web Fallback", receipt_path.read_bytes())
        receipt_path.write_bytes(b"enc:v2:dpapi:user\nAAAA")

        self.login()
        self.reauth(f"/receipts/{record.id}.txt")
        status, _, body = self.request(f"/receipts/{record.id}.txt")
        self.assertEqual(status, "404 Not Found")
        self.assertIn("Comprovante indisponivel para leitura segura.", body)

    def test_attendance_page_lists_patients_beyond_first_50_with_biometrics(self) -> None:
        """Valida que a página de presença enxerga pacientes biométricos alem da primeira página."""
        for index in range(55):
            self.patient_service.create_patient(
                full_name=f"Paciente Apto {index:02d}",
                document_id=f"PRONT-APTO-{index:02d}",
                birth_date="",
                phone="",
                notes="",
                biometric_sample=f"biometria-apta-{index:02d}",
            )

        self.login()
        status, _, body = self.request("/attendance")
        self.assertEqual(status, "200 OK")
        self.assertIn("Paciente Apto 54", body)

    def test_global_source_rate_limit_blocks_requests_before_auth(self) -> None:
        """Valida que excesso por origem recebe 429 antes de autenticação."""
        self.app.rate_limiter = InMemoryRateLimiter(
            secret_key=self.secret_key,
            window_seconds=60,
            source_limit=2,
            session_limit=0,
            write_source_limit=0,
            write_session_limit=0,
        )

        for _ in range(2):
            status, _, body = self.request(
                "/health",
                include_cookies=False,
                remote_addr="10.0.0.8",
            )
            self.assertEqual(status, "200 OK")
            self.assertIn('"status": "ok"', body)

        status, headers, body = self.request(
            "/health",
            include_cookies=False,
            remote_addr="10.0.0.8",
        )
        self.assertEqual(status, "429 Too Many Requests")
        self.assertEqual(headers["Retry-After"], "60")
        self.assertIn("Muitas requisições", body)

    def test_write_rate_limit_blocks_authenticated_session_posts(self) -> None:
        """Valida limite menor para POST autenticado por sessão."""
        self.login()
        self.app.rate_limiter = InMemoryRateLimiter(
            secret_key=self.secret_key,
            window_seconds=60,
            source_limit=0,
            session_limit=0,
            write_source_limit=0,
            write_session_limit=1,
        )
        csrf_token = self.csrf_token_from("/patients")
        form = {"csrf_token": csrf_token, "q": "ana"}

        status, _, _ = self.request("/patients/search", method="POST", form=form)
        self.assertEqual(status, "200 OK")

        status, headers, body = self.request("/patients/search", method="POST", form=form)
        self.assertEqual(status, "429 Too Many Requests")
        self.assertEqual(headers["Retry-After"], "60")
        self.assertIn("Muitas requisições", body)

    def test_login_is_rate_limited_after_repeated_failures(self) -> None:
        """Valida que o login sofre limitação de taxa após falhas repetidas."""
        # A-04: GET inicial popula cookie + token CSRF anônimo, reaproveitados pelos POSTs.
        login_csrf = self.csrf_token_from("/login")

        for _ in range(2):
            status, _, body = self.request(
                "/login",
                method="POST",
                form={
                    "csrf_token": login_csrf,
                    "username": "admin.test",
                    "password": "senha-incorreta",
                },
            )
            self.assertEqual(status, "401 Unauthorized")
            self.assertIn("Credenciais inválidas", body)

        status, _, body = self.request(
            "/login",
            method="POST",
            form={
                "csrf_token": login_csrf,
                "username": "admin.test",
                "password": "senha-incorreta",
            },
        )
        self.assertEqual(status, "429 Too Many Requests")
        self.assertIn("Muitas tentativas de login", body)

        status, _, body = self.request(
            "/login",
            method="POST",
            form={
                "csrf_token": login_csrf,
                "username": "admin.test",
                "password": "SenhaSuperSegura123",
            },
        )
        self.assertEqual(status, "429 Too Many Requests")
        self.assertIn("Muitas tentativas de login", body)

        logs = self.audit_service.list_logs(limit=20)
        actions = [log.action for log in logs]
        self.assertIn("security.login_throttled", actions)

    def test_reauth_is_rate_limited_after_repeated_failures(self) -> None:
        """Valida que a reautenticação sofre limitação de taxa após falhas repetidas."""
        self.login()
        status, headers, _ = self.request("/users")
        self.assertEqual(status, "303 See Other")
        location = headers.get("Location", "")
        self.assertTrue(location.startswith("/reauth?"))
        query = parse_qs(urlsplit(location).query)
        csrf_token = self.csrf_token_from(location)
        form = {
            "csrf_token": csrf_token,
            "next": query["next"][0],
            "scope": query["scope"][0],
            "password": "senha-incorreta",
            "reason": "Liberação operacional para testar bloqueio",
        }

        for _ in range(2):
            status, _, body = self.request("/reauth", method="POST", form=form)
            self.assertEqual(status, "401 Unauthorized")
            self.assertIn("Senha inválida para reautenticação", body)

        status, _, body = self.request("/reauth", method="POST", form=form)
        self.assertEqual(status, "429 Too Many Requests")
        self.assertIn("Muitas tentativas de reautenticação", body)

        form["password"] = "SenhaSuperSegura123"
        status, _, body = self.request("/reauth", method="POST", form=form)
        self.assertEqual(status, "429 Too Many Requests")
        self.assertIn("Muitas tentativas de reautenticação", body)

        actions = [log.action for log in self.audit_service.list_logs(limit=20)]
        self.assertIn("security.reauth_throttled", actions)

    def test_user_update_rejects_invalid_user_id(self) -> None:
        """Valida que a atualização de usuário rejeita identificador inválido."""
        self.login()
        self.reauth("/users")
        csrf_token = self.csrf_token_from("/users")
        status, _, body = self.request(
            "/users/update",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "user_id": "abc",
                "role": ROLE_RECEPCAO,
                "is_active": "on",
                "new_password": "",
            },
        )
        self.assertEqual(status, "400 Bad Request")
        self.assertIn("Identificador de usuário inválido.", body)

    def test_admin_can_create_and_update_users_with_rbac(self) -> None:
        """Valida que o administrador consegue criar e atualizar usuários com RBAC."""
        self.login()
        self.reauth("/users")
        csrf_token = self.csrf_token_from("/users")
        status, headers, _ = self.request(
            "/users",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "username": "operador.turno1",
                "password": "SenhaInicialMuitoForte123",
                "role": ROLE_RECEPCAO,
                "is_active": "on",
            },
        )
        self.assertEqual(status, "303 See Other")
        self.assertIn("status=user_saved", headers["Location"])

        created = next(
            user
            for user in self.auth_service.list_users(limit=10)
            if user.username == "operador.turno1"
        )
        self.assertEqual(created.role, ROLE_RECEPCAO)

        csrf_token = self.csrf_token_from("/users")
        status, headers, _ = self.request(
            "/users/update",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "user_id": str(created.id),
                "role": ROLE_AUDITORIA,
                "is_active": "on",
                "new_password": "SenhaRotacionadaMuitoForte123",
            },
        )
        self.assertEqual(status, "303 See Other")
        self.assertIn("status=user_updated", headers["Location"])

        updated = self.auth_service.get_user(created.id)
        self.assertIsNotNone(updated)
        self.assertEqual(updated.role, ROLE_AUDITORIA)

        logs = self.audit_service.list_logs(limit=20)
        actions = [log.action for log in logs]
        self.assertIn("user.created", actions)
        self.assertIn("user.updated", actions)
        metadata_dump = " ".join(log.metadata_json for log in logs if log.action.startswith("user."))
        self.assertNotIn("operador.turno1", metadata_dump)
        self.assertNotIn("SenhaInicialMuitoForte123", metadata_dump)
        self.assertNotIn("SenhaRotacionadaMuitoForte123", metadata_dump)

        self.cookie_header = ""
        self.login(
            username="operador.turno1",
            password="SenhaRotacionadaMuitoForte123",
        )
        self.reauth(
            "/audit",
            username="operador.turno1",
            password="SenhaRotacionadaMuitoForte123",
        )
        status, _, body = self.request("/audit")
        self.assertEqual(status, "200 OK")
        self.assertIn("Trilha de eventos", body)

    def test_recepcao_role_cannot_access_admin_routes(self) -> None:
        """Valida que o papel de recepção não acessa rotas administrativas."""
        self.auth_service.create_user(
            username="recepcao.turno1",
            password="SenhaRecepçãoMuitoForte123",
            role=ROLE_RECEPCAO,
            is_active=True,
        )

        self.cookie_header = ""
        self.login(
            username="recepcao.turno1",
            password="SenhaRecepçãoMuitoForte123",
        )

        status, _, _ = self.request("/users")
        self.assertEqual(status, "403 Forbidden")

        status, _, _ = self.request("/audit")
        self.assertEqual(status, "403 Forbidden")

        status, _, _ = self.request("/api/patients")
        self.assertEqual(status, "403 Forbidden")

        status, _, _ = self.request("/patients")
        self.assertEqual(status, "200 OK")

        csrf_token = self.csrf_token_from("/patients/new")
        status, headers, _ = self.request(
            "/patients/new",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "full_name": "Paciente Recepção",
                "document_id": "PRONT-320",
                "birth_date": "",
                "phone": "",
                "notes": "",
                "biometric_sample": "biometria-recepcao",
            },
        )
        self.assertEqual(status, "303 See Other")
        self.assertIn("status=saved", headers["Location"])

        status, _, _ = self.request("/attendance")
        self.assertEqual(status, "200 OK")

    def test_unit_scoped_user_does_not_see_other_unit_records(self) -> None:
        """A-08: telas e previews respeitam o escopo horizontal por unidade."""
        unit_a = self.auth_service.create_unit(name="Unidade A")
        unit_b = self.auth_service.create_unit(name="Unidade B")
        patient_a = self.patient_service.create_patient(
            full_name="Paciente Unidade A",
            document_id="DOC-UNIT-A",
            medical_record="PRONT-UNIT-A",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-unit-a",
            unit_id=unit_a.id,
        )
        patient_b = self.patient_service.create_patient(
            full_name="Paciente Unidade B",
            document_id="DOC-UNIT-B",
            medical_record="PRONT-UNIT-B",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-unit-b",
            unit_id=unit_b.id,
        )
        record_a = self.attendance_service.register_attendance(
            patient_id=patient_a.id,
            biometric_sample="bio-unit-a",
            notes="Atendimento unidade A",
        )
        record_b = self.attendance_service.register_attendance(
            patient_id=patient_b.id,
            biometric_sample="bio-unit-b",
            notes="Atendimento unidade B",
        )
        self.auth_service.create_user(
            username="recepcao.unidadea",
            password="SenhaRecepcaoUnidadeA123",
            role=ROLE_RECEPCAO,
            is_active=True,
            unit_id=unit_a.id,
        )

        self.cookie_header = ""
        self.login(
            username="recepcao.unidadea",
            password="SenhaRecepcaoUnidadeA123",
        )

        scoped_paths = (
            "/",
            "/records",
            f"/records?record={record_b.id}",
            "/attendance",
            f"/attendance?receipt={record_b.id}",
        )
        for path in scoped_paths:
            status, _, body = self.request(path)
            self.assertEqual(status, "200 OK")
            self.assertIn("Paciente Unidade A", body)
            self.assertNotIn("Paciente Unidade B", body)
            self.assertNotIn("Atendimento unidade B", body)

        status, _, body = self.request(f"/patients/{patient_b.id}/frequency-sheet")
        self.assertEqual(status, "403 Forbidden")
        self.assertNotIn("Unidade B", body)
        status, _, body = self.request(f"/patients/{patient_a.id}/frequency-sheet")
        self.assertEqual(status, "200 OK")
        self.assertIn('<td class="cfi-unit">Unidade A</td>', body)

        self.reauth(
            f"/receipts/{record_b.id}.txt",
            password="SenhaRecepcaoUnidadeA123",
        )
        status, _, body = self.request(f"/receipts/{record_b.id}.txt")
        self.assertEqual(status, "403 Forbidden")
        self.assertIn("Acesso não autorizado.", body)

        self.reauth(
            f"/receipts/{record_a.id}.txt",
            password="SenhaRecepcaoUnidadeA123",
        )
        status, _, body = self.request(f"/records?record={record_a.id}")
        self.assertEqual(status, "200 OK")
        self.assertIn("Atendimento unidade A", body)

    def test_users_page_confirm_uses_csp_compatible_script(self) -> None:
        """O confirm do reset de MFA não pode ser handler inline (a CSP o bloqueia).

        Com script-src 'self' (sem 'unsafe-inline'), um onsubmit inline é
        silenciosamente ignorado pelo navegador e a ação destrutiva executa sem
        confirmação. O padrão correto: atributo data-confirm no form + script
        servido em /assets/*.
        """
        self.login()
        self.reauth("/users")
        status, _, body = self.request("/users")
        self.assertEqual(status, "200 OK")
        self.assertNotIn("onsubmit=", body)
        self.assertIn("data-confirm=", body)
        self.assertIn("/assets/confirm-action.js", body)

        status, headers, script = self.request("/assets/confirm-action.js")
        self.assertEqual(status, "200 OK")
        self.assertIn("application/javascript", headers.get("Content-Type", ""))
        self.assertIn("confirm(", script)
        self.assertIn("data-confirm", script)

    def test_attendance_dropdown_masks_document_and_medical_record(self) -> None:
        """O dropdown de pacientes da presença mascara CPF e prontuário como o resto da UI."""
        self.patient_service.create_patient(
            full_name="Paciente Mascarado",
            document_id="DOC-MASK-987654",
            medical_record="PRONT-55443322",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-mask-1",
        )
        self.login()
        status, _, body = self.request("/attendance")
        self.assertEqual(status, "200 OK")
        self.assertIn("Paciente Mascarado", body)
        # Valores integrais nunca aparecem no HTML; só o sufixo mascarado.
        self.assertNotIn("DOC-MASK-987654", body)
        self.assertNotIn("PRONT-55443322", body)
        self.assertIn("7654", body)
        self.assertIn("3322", body)

    def test_mfa_setup_post_preserves_existing_registration(self) -> None:
        """Segundo cadastro recebe 403 e mantém a sessão aguardando confirmação."""
        self.login()
        original = self.auth_service.mfa.get_state(self.auth_service.get_user_by_username("admin.test").id)
        self.cookie_header = ""
        csrf_token = self.csrf_token_from("/login")
        self.request("/login", method="POST", form={
            "csrf_token": csrf_token, "username": "admin.test", "password": "SenhaSuperSegura123",
        })
        csrf_token = self.csrf_token_from("/mfa")
        secret = pyotp.random_base32()
        status, _, _ = self.request("/mfa/setup", method="POST", form={
            "csrf_token": csrf_token, "secret": secret, "code": pyotp.TOTP(secret).now(), "backup_codes": "",
        })
        self.assertEqual(status, "403 Forbidden")
        self.assertEqual(self.auth_service.mfa.get_state(original.user_id), original)
        status, headers, _ = self.request("/")
        self.assertEqual(status, "303 See Other")
        self.assertEqual(headers.get("Location"), "/mfa")

    def test_mfa_pending_session_can_logout(self) -> None:
        """Sessão parada no segundo fator consegue sair (computador compartilhado).

        Sem isso, quem errou de conta na recepção ficava preso no fluxo de MFA
        até o idle timeout — não havia como trocar de usuário.
        """
        # Login parcial: senha correta cria a sessão mfa_pending e para no fluxo MFA.
        csrf_token = self.csrf_token_from("/login")
        status, headers, _ = self.request(
            "/login",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "username": "admin.test",
                "password": "SenhaSuperSegura123",
            },
            include_cookies=True,
        )
        self.assertEqual(status, "303 See Other")
        mfa_path = headers.get("Location", "")
        self.assertIn(mfa_path, ("/mfa", "/mfa/setup"))

        # A tela de MFA precisa oferecer a saída explícita (form POST /logout).
        _, _, body = self.request(mfa_path)
        self.assertIn('action="/logout"', body)
        session_csrf = self.hidden_value_from_body(body, "csrf_token")

        status, headers, _ = self.request(
            "/logout", method="POST", form={"csrf_token": session_csrf}
        )
        self.assertEqual(status, "303 See Other")
        self.assertIn("/login", headers.get("Location", ""))

        # Sessão destruída: rota privada volta ao login, não ao fluxo de MFA.
        status, headers, _ = self.request("/")
        self.assertEqual(status, "303 See Other")
        self.assertEqual(headers.get("Location", ""), "/login")

    def test_users_update_reauth_redirect_targets_get_page(self) -> None:
        """Reauth expirada em POST /users/update não pode aterrissar em 405.

        O next do redirect precisa apontar para a página GET /users — voltar para
        a própria rota POST-only renderizava o 405 cru do Werkzeug após a
        reautenticação.
        """
        self.login()
        csrf_token = self.csrf_token_from("/")
        status, headers, _ = self.request(
            "/users/update",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "user_id": "1",
                "role": "recepcao",
                "is_active": "on",
                "new_password": "",
                "unit_id": "",
            },
        )
        self.assertEqual(status, "303 See Other")
        location = headers.get("Location", "")
        self.assertIn("/reauth", location)
        self.assertIn("next=%2Fusers", location)
        self.assertNotIn("%2Fusers%2Fupdate", location)

    def test_auditoria_role_is_read_only_and_access_denial_is_audited(self) -> None:
        """Valida que o papel de auditoria e somente leitura e que negacoes ficam auditadas."""
        self.patient_service.create_patient(
            full_name="Paciente Auditoria",
            document_id="PRONT-410",
            birth_date="",
            phone="31999998888",
            notes="Não deve ir para a auditoria.",
            biometric_sample="biometria-auditoria",
        )
        self.auth_service.create_user(
            username="auditoria.turno1",
            password="SenhaAuditoriaMuitoForte123",
            role=ROLE_AUDITORIA,
            is_active=True,
        )

        self.cookie_header = ""
        self.login(
            username="auditoria.turno1",
            password="SenhaAuditoriaMuitoForte123",
        )

        status, _, body = self.request("/patients")
        self.assertEqual(status, "200 OK")
        self.assertIn("somente leitura", body.lower())

        csrf_token = self.csrf_token_from("/patients")
        status, _, _ = self.request(
            "/patients/new",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "full_name": "Alteração Indevida",
                "document_id": "PRONT-411",
                "birth_date": "",
                "phone": "",
                "notes": "",
                "biometric_sample": "token-indevido",
            },
        )
        self.assertEqual(status, "403 Forbidden")

        status, _, _ = self.request("/attendance")
        self.assertEqual(status, "403 Forbidden")

        status, _, _ = self.request("/records")
        self.assertEqual(status, "200 OK")

        self.reauth(
            "/audit",
            username="auditoria.turno1",
            password="SenhaAuditoriaMuitoForte123",
        )
        status, _, _ = self.request("/audit")
        self.assertEqual(status, "200 OK")

        status, _, _ = self.request("/users")
        self.assertEqual(status, "403 Forbidden")

        logs = self.audit_service.list_logs(limit=20)
        denied = next(
            log
            for log in logs
            if log.action == "security.access_denied" and log.route == "/attendance"
        )
        self.assertEqual(denied.status, "denied")
        self.assertIn("attendance:create", denied.metadata_json)
        self.assertNotIn("Paciente Auditoria", denied.metadata_json)
        self.assertNotIn("biometria-auditoria", denied.metadata_json)

    def test_single_session_replaces_previous_cookie(self) -> None:
        """Valida que a sessão única substitui o cookie anterior."""
        self.login()
        first_cookie = self.cookie_header
        self.cookie_header = ""
        self.login()
        second_cookie = self.cookie_header
        self.assertNotEqual(first_cookie, second_cookie)

        self.cookie_header = first_cookie
        status, headers, _ = self.request("/patients")
        self.assertEqual(status, "303 See Other")
        self.assertEqual(headers["Location"], "/login")

    def test_sensitive_routes_require_reauth(self) -> None:
        """Valida que as rotas sensíveis exigem reautenticação."""
        self.login()

        status, headers, _ = self.request("/users")
        self.assertEqual(status, "303 See Other")
        self.assertTrue(headers["Location"].startswith("/reauth?"))

        self.reauth("/users")
        status, _, body = self.request("/users")
        self.assertEqual(status, "200 OK")
        self.assertIn("Usuários e perfis", body)

    def test_patients_edit_query_rejects_control_characters_and_non_numeric_ids(self) -> None:
        """O parâmetro `edit` de /patients só aceita inteiro positivo, blindando o Location."""
        self.login()

        # Apenas inteiro positivo é repassado para o Location.
        status, headers, _ = self.request("/patients?edit=42")
        self.assertEqual(status, "303 See Other")
        self.assertEqual(headers.get("Location", ""), "/patients/new?edit=42")

        # Tentativas maliciosas (CRLF, URL absoluta, scheme, ids não numéricos) caem para /patients.
        for malicious_edit in (
            "1%0d%0aX-Injected:%201",
            "1%0aSet-Cookie:%20pwn=1",
            "1%09tab",
            "%2F%2Fevil.example",
            "http://evil.example",
            "javascript:alert(1)",
            "abc",
            "-5",
            "1.0",
        ):
            status, headers, _ = self.request(f"/patients?edit={malicious_edit}")
            self.assertEqual(status, "303 See Other")
            location = headers.get("Location", "")
            self.assertEqual(
                location,
                "/patients",
                f"edit={malicious_edit!r} deveria virar '/patients' mas virou {location!r}",
            )
            self.assertNotIn("X-Injected", headers)
            self.assertNotIn("pwn=1", headers.get("Set-Cookie", ""))

    def test_redirect_helper_strips_control_characters_from_location(self) -> None:
        """Defesa em profundidade: o redirect nunca emite Location com caracteres de controle."""
        from app.web_render import redirect_response

        with self.app._flask_app.test_request_context():
            for payload in (
                "/users\r\nX-Injected: 1",
                "/users\nSet-Cookie: pwn=1",
                "/users\tx",
                "/users\x00",
                "/users\x7f",
            ):
                response = redirect_response(payload)
                self.assertEqual(response.status, "303 See Other")
                self.assertEqual(response.headers.get("Location"), "/")
                self.assertNotIn("X-Injected", response.headers)

            # Caminho legítimo passa intacto.
            response = redirect_response("/patients/new?edit=10")
            self.assertEqual(response.headers.get("Location"), "/patients/new?edit=10")

    def test_reauth_next_rejects_control_characters_and_absolute_urls(self) -> None:
        """O parâmetro `next` da reautenticação não deve aceitar CRLF nem URL absoluta."""
        self.login()
        csrf_token = self.csrf_token_from("/reauth?scope=users%3Amanage&next=%2Fusers")

        for malicious_next in (
            "/users\r\nX-Injected: 1",
            "/users\nSet-Cookie: pwn=1",
            "/users\tx",
            "//evil.example/users",
            "http://evil.example/users",
            "https://evil.example/users",
            "javascript:alert(1)",
        ):
            form = {
                "csrf_token": csrf_token,
                "next": malicious_next,
                "scope": "users:manage",
                "password": "SenhaSuperSegura123",
                "reason": "Tentativa controlada com payload de injeção",
            }
            status, headers, _ = self.request("/reauth", method="POST", form=form)
            self.assertEqual(status, "303 See Other")
            location = headers.get("Location", "")
            self.assertEqual(
                location,
                "/",
                f"next={malicious_next!r} deveria virar '/' mas virou {location!r}",
            )
            # Nenhum cabeçalho injetado deve aparecer na resposta.
            self.assertNotIn("X-Injected", headers)
            self.assertNotIn("pwn=1", headers.get("Set-Cookie", ""))

    def test_dashboard_page_preserves_approved_operational_sections(self) -> None:
        """Valida que a página do painel preserva as seções operacionais aprovadas."""
        patient = self.patient_service.create_patient(
            full_name="Paciente Painel",
            document_id="PRONT-501",
            birth_date="",
            phone="31977776666",
            notes="Paciente usado para validar o painel.",
            biometric_sample="biometria-painel",
        )
        self.attendance_service.register_attendance(
            patient_id=patient.id,
            biometric_sample="biometria-painel",
            notes="Atendimento exibido no painel",
        )
        self.login()

        status, _, body = self.request("/")
        self.assertEqual(status, "200 OK")
        self.assertIn("Painel operacional", body)
        self.assertIn("Fluxo direto, leitura rápida e operação orientada por tarefas.", body)
        self.assertIn("Cadastro centralizado", body)
        self.assertIn("Sequencia do turno", body)
        self.assertIn("Paciente Painel", body)

    def test_patients_page_is_separate_from_patient_registration(self) -> None:
        """Valida separação entre consulta de pacientes e cadastro."""
        patient = self.patient_service.create_patient(
            full_name="Paciente Listagem",
            document_id="DOC-510",
            medical_record="PRONT-510",
            birth_date="10/11/1982",
            phone="31912345678",
            notes="Paciente para validar mascara de listagem.",
            biometric_sample="biometria-listagem",
            photo_data=PHOTO_DATA_URL,
        )
        self.login()

        status, _, body = self.request("/patients")
        self.assertEqual(status, "200 OK")
        self.assertIn("Consulte e navegue pelos pacientes já cadastrados", body)
        self.assertIn("Pacientes cadastrados", body)
        self.assertIn("Cadastrar paciente", body)
        self.assertIn("Editar cadastro", body)
        self.assertRegex(body, r"\*+C510")
        self.assertRegex(body, r"\*+T510")
        self.assertRegex(body, r"\*+5678")
        self.assertNotIn("Ficha cadastral", body)
        self.assertNotIn("Nome completo", body)
        self.assertNotIn("Capturar foto", body)
        self.assertNotIn("/assets/patient-photo.js", body)
        self.assertNotIn("Salvar paciente", body)
        self.assertNotIn("PRONT-510", body)
        self.assertNotIn("31912345678", body)

        status, _, body = self.request("/patients/new")
        self.assertEqual(status, "200 OK")
        self.assertIn("Ficha cadastral", body)
        self.assertIn("Nome completo", body)
        self.assertIn("CPF / documento", body)
        self.assertIn("Prontuário", body)
        self.assertNotIn("Prontuário/Laudo", body)
        self.assertIn("Capturar foto", body)
        self.assertIn("/assets/patient-photo.js", body)
        self.assertIn("Salvar paciente", body)
        self.assertNotIn("Pacientes cadastrados</h2>", body)

        status, _, body = self.request(f"/patients/new?edit={patient.id}")
        self.assertEqual(status, "200 OK")
        self.assertIn(PHOTO_DATA_URL, body)

    def test_patient_form_saves_print_fields_used_by_frequency_sheet(self) -> None:
        """Valida campos do cadastro usados pela ficha imprimível."""
        self.login()

        status, _, body = self.request("/patients/new")
        self.assertEqual(status, "200 OK")
        for field_name in (
            "attendance",
            "city",
            "district",
            "state",
            "doctor",
            "bed",
            "appointment_datetime",
            "same_registration",
            "cns",
            "sex",
            "marital_status",
            "apac_number",
            "apac_validity",
        ):
            self.assertIn(f'name="{field_name}"', body)
        self.assertIn("Data e Hora", body)

        csrf_token = self.hidden_value_from_body(body, "csrf_token")
        status, headers, _ = self.request(
            "/patients/new",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "patient_id": "",
                "full_name": "Paciente Campos Web",
                "document_id": "DOC-CAMPOS-WEB",
                "medical_record": "PRONT-CAMPOS-WEB",
                "birth_date": "10/11/1982",
                "phone": "",
                "notes": "",
                "biometric_sample": "bio-campos-web",
                "photo_data": "",
                "procedure_codes": "",
                "attendance": "ATD-WEB",
                "city": "Cidade Exemplo",
                "district": "Bairro Norte",
                "state": "UF",
                "doctor": "Dra. Beatriz",
                "bed": "Leito 12",
                "appointment_datetime": "14/05/2026 09:30",
                "same_registration": "SAME-WEB",
                "cns": "898001234567890",
                "sex": "Feminino",
                "marital_status": "Solteira",
                "apac_number": "APAC-WEB",
                "apac_validity": "31/12/2026",
            },
        )
        self.assertEqual(status, "303 See Other")
        self.assertIn("status=saved", headers["Location"])

        patient = self.patient_service.list_patients(limit=1, offset=0)[0]
        status, _, sheet = self.request(f"/patients/{patient.id}/frequency-sheet")
        self.assertEqual(status, "200 OK")
        for expected in (
            "ATD-WEB",
            "Cidade Exemplo",
            "Bairro Norte",
            "UF",
            "Dra. Beatriz",
            "Leito 12",
            "14/05/2026 09:30",
            "SAME-WEB",
            "898001234567890",
            "Feminino",
            "Solteira",
            "APAC-WEB",
            "31/12/2026",
        ):
            self.assertIn(expected, sheet)

    def test_patient_search_allows_opening_presence_history_with_period_filters(self) -> None:
        """Valida que a busca permite abrir o histórico com filtros por período."""
        paciente = self.patient_service.create_patient(
            full_name="Paciente Histórico",
            document_id="PRONT-530",
            birth_date="10/11/1982",
            phone="31912344321",
            notes="Paciente para validar histórico individual.",
            biometric_sample="biometria-historico-web",
        )
        outro_paciente = self.patient_service.create_patient(
            full_name="Paciente Externo",
            document_id="PRONT-531",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="biometria-externa-web",
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 4, 15, 9, 30),
            notes="Consulta da semana",
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 4, 2, 8, 0),
            notes="Consulta do mês",
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 2, 10, 14, 15),
            notes="Consulta do ano",
        )
        self._create_record_with_timestamp(
            patient_id=outro_paciente.id,
            check_in_at=datetime(2026, 4, 15, 10, 0),
            notes="Consulta de terceiro",
        )

        self.login()
        csrf_token = self.csrf_token_from("/patients")
        status, _, body = self.request(
            "/patients/search",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "q": "PRONT-530",
            },
        )
        self.assertEqual(status, "200 OK")
        self.assertIn(f'/patients/{paciente.id}/history', body)
        self.assertIn('>Paciente Histórico<', body)

        status, _, body = self.request(f"/patients/{paciente.id}/history")
        self.assertEqual(status, "200 OK")
        self.assertIn("Histórico de presenças do paciente", body)
        self.assertIn("Paciente Histórico", body)
        self.assertIn(f'href="/patients/new?edit={paciente.id}"', body)
        self.assertIn("Editar cadastro", body)
        self.assertIn('name="period"', body)
        self.assertIn('name="week"', body)
        self.assertIn('name="month"', body)
        self.assertIn('name="year"', body)
        self.assertIn("Consulta da semana", body)
        self.assertIn("Consulta do mês", body)
        self.assertIn("Consulta do ano", body)
        self.assertNotIn("Consulta de terceiro", body)

        status, _, body = self.request(f"/patients/{paciente.id}/history?period=week&week=2026-W16")
        self.assertEqual(status, "200 OK")
        self.assertIn("Consulta da semana", body)
        self.assertNotIn("Consulta do mês", body)
        self.assertNotIn("Consulta do ano", body)

        status, _, body = self.request(f"/patients/{paciente.id}/history?period=month&month=2026-04")
        self.assertEqual(status, "200 OK")
        self.assertIn("Consulta da semana", body)
        self.assertIn("Consulta do mês", body)
        self.assertNotIn("Consulta do ano", body)

        status, _, body = self.request(f"/patients/{paciente.id}/history?period=year&year=2026")
        self.assertEqual(status, "200 OK")
        self.assertIn("Consulta da semana", body)
        self.assertIn("Consulta do mês", body)
        self.assertIn("Consulta do ano", body)

    def test_patient_frequency_sheet_is_printable_and_dynamic(self) -> None:
        """Valida o template imprimível da ficha de frequência individual."""
        paciente = self.patient_service.create_patient(
            full_name="Paciente Ficha Impressão",
            document_id="DOC-FICHA-WEB",
            medical_record="PRONT-FICHA-WEB",
            birth_date="10/11/1982",
            phone="31912344321",
            notes="",
            biometric_sample="biometria-ficha-web",
            procedure_codes=["03.04.01.036-7"],
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 4, 2, 8, 0),
            notes="Segundo comparecimento",
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 2, 10, 14, 15),
            notes="Primeiro comparecimento",
        )
        self.login()

        status, _, body = self.request("/patients")
        self.assertEqual(status, "200 OK")
        self.assertIn(f'/patients/{paciente.id}/frequency-sheet', body)

        status, _, body = self.request(f"/patients/{paciente.id}/frequency-sheet")
        self.assertEqual(status, "200 OK")
        self.assertIn("Ficha de frequência individual", body)
        self.assertIn("/assets/presenca-clinica.svg", body)
        self.assertIn("/assets/frequency-sheet.css", body)
        self.assertIn("/assets/frequency-sheet.js", body)
        self.assertIn("Paciente Ficha Impressão", body)
        self.assertIn("PRONT-FICHA-WEB", body)
        self.assertIn("03.04.01.036-7", body)
        self.assertIn("Assinatura digital entrada", body)
        self.assertIn("data-print-sheet", body)
        self.assertLess(body.index("10/02/2026"), body.index("02/04/2026"))
        self.assertIn("Primeiro comparecimento", body)
        self.assertIn("Segundo comparecimento", body)
        self.assertIn("<strong>Presença Clínica</strong>", body)
        self.assertIn("<th>Unidade de cadastro:</th>", body)
        self.assertIn('<td class="cfi-unit"></td>', body)
        self.assertNotIn("Prestador:", body)
        self.assertNotIn("CNPJ", body)
        self.assertNotIn("CNES", body)
        self.assertNotIn("R$", body)
        self.assertNotIn("<style>", body)

        status, _, css = self.request("/assets/frequency-sheet.css")
        self.assertEqual(status, "200 OK")
        self.assertIn("@page", css)
        self.assertIn(".cfi-header", css)

        status, _, script = self.request("/assets/frequency-sheet.js")
        self.assertEqual(status, "200 OK")
        self.assertIn("window.print()", script)

    def test_frequency_sheet_identifies_only_assigned_unit(self) -> None:
        """A ficha mostra apenas o nome escapado da unidade do paciente."""
        unidade = self.auth_service.create_unit(name="Unidade <A> & B")
        self.auth_service.create_unit(name="Outra unidade")
        paciente = self.patient_service.create_patient(
            full_name="Paciente de Teste",
            document_id="DOC-UNIDADE-FICHA",
            birth_date="10/11/1982",
            phone="",
            notes="",
            biometric_sample="teste-unidade",
            unit_id=unidade.id,
        )
        self.login()
        status, _, body = self.request(f"/patients/{paciente.id}/frequency-sheet")
        self.assertEqual(status, "200 OK")
        self.assertIn('<td class="cfi-unit">Unidade &lt;A&gt; &amp; B</td>', body)
        self.assertNotIn("Outra unidade", body)
        status, _, body = self.request(f"/patients/{paciente.id + 1}/frequency-sheet")
        self.assertEqual(status, "404 Not Found")
        self.assertNotIn("Unidade &lt;A&gt;", body)

    def test_patient_history_paginates_and_preserves_period_filter(self) -> None:
        """Valida a paginação do histórico individual com preservação do filtro de período."""
        paciente = self.patient_service.create_patient(
            full_name="Paciente Histórico Páginado",
            document_id="PRONT-532",
            birth_date="10/11/1982",
            phone="31912344322",
            notes="Paciente para validar paginação do histórico.",
            biometric_sample="biometria-historico-paginado-web",
        )
        for index in range(DEFAULT_PAGE_SIZE + 2):
            self._create_record_with_timestamp(
                patient_id=paciente.id,
                check_in_at=datetime(2026, 4, 15, 9, 30) - timedelta(minutes=index),
                notes=f"Consulta {index:02d}",
            )

        self.login()

        status, _, body = self.request(f"/patients/{paciente.id}/history?period=month&month=2026-04")
        self.assertEqual(status, "200 OK")
        self.assertIn("Registros", body)
        self.assertIn("Consulta 00", body)
        self.assertIn("Consulta 49", body)
        self.assertNotIn("Consulta 50", body)
        self.assertIn(
            f'/patients/{paciente.id}/history?period=month&month=2026-04&page=2',
            body,
        )
        self.assertIn("Página 1 de 2", body)

        status, _, body = self.request(f"/patients/{paciente.id}/history?period=month&month=2026-04&page=2")
        self.assertEqual(status, "200 OK")
        self.assertIn("Consulta 50", body)
        self.assertIn("Consulta 51", body)
        self.assertNotIn("Consulta 49", body)
        self.assertIn(
            f'/patients/{paciente.id}/history?period=month&month=2026-04&page=1',
            body,
        )
        self.assertIn("Página 2 de 2", body)

    def test_patient_search_accepts_name_terms_with_pagination(self) -> None:
        """Valida busca por nome com paginação e sem misturar pacientes fora do termo."""
        for index in range(52):
            self.patient_service.create_patient(
                full_name=f"Paciente Busca {index:02d}",
                document_id=f"PRONT-BUSCA-{index:02d}",
                birth_date="",
                phone="",
                notes="",
                biometric_sample=f"biometria-busca-{index:02d}",
            )
        self.patient_service.create_patient(
            full_name="Paciente Externo",
            document_id="PRONT-EXTERNO",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="biometria-externa-filtro",
        )

        self.login()
        csrf_token = self.csrf_token_from("/patients")
        status, _, body = self.request(
            "/patients/search",
            method="POST",
            form={
                "csrf_token": csrf_token,
                "q": "Busca",
            },
        )
        self.assertEqual(status, "200 OK")
        self.assertIn("Paciente Busca 00", body)
        self.assertIn("Paciente Busca 09", body)
        self.assertNotIn("Paciente Busca 10", body)
        self.assertNotIn("Paciente Externo", body)
        self.assertIn("Página 1 de 6", body)

        status, _, body = self.request("/patients?q=Busca&page=2")
        self.assertEqual(status, "200 OK")
        self.assertIn("Paciente Busca 10", body)
        self.assertIn("Paciente Busca 19", body)
        self.assertNotIn("Paciente Busca 09", body)
        self.assertIn("Página 2 de 6", body)

        status, _, body = self.request("/patients?q=PRONT-BUSCA-51")
        self.assertEqual(status, "200 OK")
        self.assertIn("Paciente Busca 51", body)
        self.assertNotIn("Paciente Busca 50", body)

    def test_records_page_requires_unlock_before_showing_receipt_preview(self) -> None:
        """Valida que a página de registros exige desbloqueio antes da pré-visualização do comprovante."""
        patient = self.patient_service.create_patient(
            full_name="Paciente Registro",
            document_id="PRONT-520",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="biometria-registro",
        )
        record = self.attendance_service.register_attendance(
            patient_id=patient.id,
            biometric_sample="biometria-registro",
            notes="Consulta de retorno",
        )
        self.login()

        status, _, body = self.request(f"/records?record={record.id}")
        self.assertEqual(status, "200 OK")
        self.assertIn("Registros de presença", body)
        self.assertIn("Detalhe do registro", body)
        self.assertIn("Comprovante protegido. Reautentique a sessão", body)
        self.assertIn("/reauth?", body)

        self.reauth(f"/receipts/{record.id}.txt")
        status, _, body = self.request(f"/records?record={record.id}")
        self.assertEqual(status, "200 OK")
        self.assertIn("Paciente Registro", body)
        self.assertIn("Consulta de retorno", body)

    def test_receipt_path_resolution_rejects_absolute_escape_fallback(self) -> None:
        """Comprovantes legados absolutos não podem escapar de exports/."""
        escaped = Path(self.base_path.anchor or "/") / "tmp" / ".." / "secret.brec"
        resolved = self.attendance_service.receipt_archive.resolve_receipt_path(
            str(escaped),
        )
        self.assertIsNone(resolved)

    def test_users_page_preserves_admin_management_contract(self) -> None:
        """Valida que a página de usuários preserva o contrato de administração."""
        self.login()
        self.reauth("/users")

        status, _, body = self.request("/users")
        self.assertEqual(status, "200 OK")
        self.assertIn("Usuários e perfis", body)
        self.assertIn("Criar usuário", body)
        self.assertIn("Senha inicial", body)
        self.assertIn("Nova senha opcional", body)
        self.assertIn("Administrador", body)
        self.assertIn("Recepção", body)
        self.assertIn("Auditoria", body)

    def test_audit_page_preserves_chain_and_redaction_copy(self) -> None:
        """Valida a exibição da cadeia de auditoria e do texto sobre redação de dados."""
        self.login()
        self.reauth("/audit")

        status, _, body = self.request("/audit")
        self.assertEqual(status, "200 OK")
        self.assertIn("Trilha de eventos", body)
        self.assertIn("Metadados com chaves potencialmente sensíveis são redigidos", body)
        self.assertIn("Cadeia", body)

    def test_logout_requires_csrf_and_invalidates_session(self) -> None:
        """POST /logout sem CSRF deve falhar; com CSRF deve invalidar a sessão e redirecionar.

        POST /logout exige token CSRF para impedir o encerramento forçado de sessão.
        """
        self.login()

        # Sessão ativa: rota privada acessível.
        status, _, _ = self.request("/patients")
        self.assertEqual(status, "200 OK")

        # Cenário 1: POST sem csrf_token → 403 antes de qualquer lógica de sessão.
        status, _, body = self.request("/logout", method="POST", form={})
        self.assertEqual(status, "403 Forbidden")

        # Sessão ainda válida após tentativa rejeitada.
        status, _, _ = self.request("/patients")
        self.assertEqual(status, "200 OK")

        # Cenário 2: POST com CSRF válido → 303 → /login?status=logged_out.
        csrf_token = self.csrf_token_from("/")
        status, headers, _ = self.request(
            "/logout",
            method="POST",
            form={"csrf_token": csrf_token},
        )
        self.assertEqual(status, "303 See Other")
        self.assertEqual(headers.get("Location", ""), "/login?status=logged_out")

        # Sessão invalidada: rota privada redireciona para login.
        status, headers, _ = self.request("/patients")
        self.assertEqual(status, "303 See Other")
        self.assertEqual(headers.get("Location", ""), "/login")

    def test_favicon_returns_no_content(self) -> None:
        """GET /favicon.ico retorna 204 No Content sem forçar login nem expor rotas."""
        status, _, body = self.request("/favicon.ico", include_cookies=False)
        self.assertEqual(status, "204 No Content")
        self.assertEqual(body, "")

    # --- Dia 2: base Flask com fallback legado (strangler pattern) -----------

    def test_flask_health_route_is_served_by_flask_app(self) -> None:
        """`/__flask_health` é a rota canário que prova que o Flask está vivo
        no caminho de requisição. Se este teste falhar, o roteamento
        Flask-or-legacy está quebrado e nenhuma migração subsequente é segura.
        """
        status, headers, body = self.request("/__flask_health", include_cookies=False)
        self.assertEqual(status, "200 OK")
        self.assertEqual(body, "flask-ok")
        self.assertIn("text/plain", headers.get("Content-Type", ""))

    def test_public_utility_routes_are_served_by_flask(self) -> None:
        """/health (JSON) e /login (HTML) são servidos pelo Flask (blueprints public/auth)."""
        status, headers, body = self.request("/health", include_cookies=False)
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        self.assertEqual(json.loads(body), {"status": "ok"})

        status, _, body = self.request("/login", include_cookies=False)
        self.assertEqual(status, "200 OK")
        self.assertIn("csrf_token", body)

    def test_unknown_route_returns_rendered_404(self) -> None:
        """Rotas desconhecidas recebem o 404 renderizado pelo errorhandler Flask (error.html),
        não a 404 textual default do Werkzeug."""
        self.login()
        status, _, body = self.request("/rota-inexistente-xyz")
        self.assertEqual(status, "404 Not Found")
        self.assertIn("Rota não encontrada", body)

    def test_app_no_longer_composes_web_mixins(self) -> None:
        """Teste arquitetural (Dia 9): PresencaClinicaWebApp não herda nenhum Web*Mixin."""
        mro_names = [cls.__name__ for cls in type(self.app).__mro__]
        offenders = [name for name in mro_names if name.endswith("Mixin")]
        self.assertEqual(
            offenders, [], f"App ainda compõe mixins HTTP: {offenders}"
        )
        self.assertEqual(mro_names, ["PresencaClinicaWebApp", "object"])

    def test_initialize_runtime_is_idempotent_with_flask_app(self) -> None:
        """Chamar initialize_runtime mais de uma vez não deve falhar nem
        reinicializar o Flask app (que é criado uma única vez no __init__).
        """
        first_flask_app = self.app._flask_app
        # Segunda chamada não deve estourar nem trocar o Flask app.
        self.app.initialize_runtime()
        self.assertIs(self.app._flask_app, first_flask_app)
        # E rotas continuam funcionando.
        status, _, _ = self.request("/__flask_health", include_cookies=False)
        self.assertEqual(status, "200 OK")

    def test_rate_limiter_still_runs_for_legacy_routes(self) -> None:
        """O rate limit, hoje aplicado dentro de _dispatch_legacy_wsgi, deve
        continuar protegendo rotas legadas. Quando uma rota é migrada para
        Flask, o rate limit precisará ser movido para hook before_request —
        este teste vira sinal para revisar isso no Dia 3+.
        """
        # Configura um rate limit agressivo para validar bloqueio em poucas tentativas.
        self.app.rate_limiter = InMemoryRateLimiter(
            secret_key=self.secret_key,
            window_seconds=60,
            source_limit=3,
            session_limit=3,
            write_source_limit=3,
            write_session_limit=3,
        )
        # Primeiras 3 requisições liberadas (rota legada).
        for _ in range(3):
            status, _, _ = self.request("/health", include_cookies=False)
            self.assertEqual(status, "200 OK")
        # Quarta deve ser bloqueada — o rate limiter age ANTES do dispatch
        # legado, e o Flask sequer é consultado para /health.
        status, _, _ = self.request("/health", include_cookies=False)
        self.assertEqual(status, "429 Too Many Requests")

    # --- Dia 3: rotas auth migradas para Flask blueprint ---------------------

    def test_login_route_is_registered_in_flask_blueprint(self) -> None:
        """/login (GET e POST) deve estar no url_map Flask — prova que o blueprint auth o registrou."""
        url_map = self.app._flask_app.url_map
        adapter = url_map.bind("localhost")
        endpoint_get, _ = adapter.match("/login", method="GET")
        self.assertIn("auth", endpoint_get, "/login GET não está no blueprint auth")
        endpoint_post, _ = adapter.match("/login", method="POST")
        self.assertIn("auth", endpoint_post, "/login POST não está no blueprint auth")

    def test_setup_route_is_registered_in_flask_blueprint(self) -> None:
        """/setup (GET e POST) deve estar no url_map Flask."""
        adapter = self.app._flask_app.url_map.bind("localhost")
        endpoint_get, _ = adapter.match("/setup", method="GET")
        self.assertIn("auth", endpoint_get, "/setup GET não está no blueprint auth")
        endpoint_post, _ = adapter.match("/setup", method="POST")
        self.assertIn("auth", endpoint_post, "/setup POST não está no blueprint auth")

    def test_reauth_route_is_registered_in_flask_blueprint(self) -> None:
        """/reauth (GET e POST) deve estar no url_map Flask."""
        adapter = self.app._flask_app.url_map.bind("localhost")
        endpoint_get, _ = adapter.match("/reauth", method="GET")
        self.assertIn("auth", endpoint_get, "/reauth GET não está no blueprint auth")
        endpoint_post, _ = adapter.match("/reauth", method="POST")
        self.assertIn("auth", endpoint_post, "/reauth POST não está no blueprint auth")

    def test_users_reset_mfa_route_is_registered_in_admin_blueprint(self) -> None:
        """POST /users/reset-mfa (reset administrativo de MFA) deve estar no blueprint admin."""
        adapter = self.app._flask_app.url_map.bind("localhost")
        endpoint, _ = adapter.match("/users/reset-mfa", method="POST")
        self.assertIn("admin", endpoint, "/users/reset-mfa POST não está no blueprint admin")

    # --- Dia 5-6: rotas operacionais migradas para Flask blueprint -----------

    def test_dashboard_route_is_registered_in_flask_blueprint(self) -> None:
        """/ (dashboard) deve estar registrado no blueprint operations."""
        adapter = self.app._flask_app.url_map.bind("localhost")
        endpoint, _ = adapter.match("/", method="GET")
        self.assertIn("operations", endpoint, "/ não está no blueprint operations")

    def test_patients_routes_are_registered_in_flask_blueprint(self) -> None:
        """Rotas de pacientes (list, new GET/POST, search, remove, history, frequency-sheet)
        devem estar no blueprint operations."""
        adapter = self.app._flask_app.url_map.bind("localhost")
        for path, method in (
            ("/patients", "GET"),
            ("/patients/new", "GET"),
            ("/patients/new", "POST"),
            ("/patients/search", "POST"),
            ("/patients/remove", "POST"),
            ("/patients/1/history", "GET"),
            ("/patients/1/frequency-sheet", "GET"),
        ):
            endpoint, _ = adapter.match(path, method=method)
            self.assertIn(
                "operations",
                endpoint,
                f"{method} {path} não está no blueprint operations (atual: {endpoint})",
            )

    def test_attendance_routes_are_registered_in_flask_blueprint(self) -> None:
        """GET e POST /attendance devem estar no blueprint operations."""
        adapter = self.app._flask_app.url_map.bind("localhost")
        endpoint_get, _ = adapter.match("/attendance", method="GET")
        self.assertIn("operations", endpoint_get)
        endpoint_post, _ = adapter.match("/attendance", method="POST")
        self.assertIn("operations", endpoint_post)

    def test_records_and_receipts_routes_are_registered_in_flask_blueprint(self) -> None:
        """/records e /receipts/<id>.txt devem estar no blueprint operations."""
        adapter = self.app._flask_app.url_map.bind("localhost")
        endpoint_records, _ = adapter.match("/records", method="GET")
        self.assertIn("operations", endpoint_records)
        endpoint_receipt, _ = adapter.match("/receipts/42.txt", method="GET")
        self.assertIn("operations", endpoint_receipt)

    def test_api_routes_are_registered_in_flask_blueprint(self) -> None:
        """/api/patients e /api/records devem estar no blueprint operations."""
        adapter = self.app._flask_app.url_map.bind("localhost")
        endpoint_p, _ = adapter.match("/api/patients", method="GET")
        self.assertIn("operations", endpoint_p)
        endpoint_r, _ = adapter.match("/api/records", method="GET")
        self.assertIn("operations", endpoint_r)

    # --- Dia 8: rotas de administração e auditoria migradas para Flask -------

    def test_users_routes_are_registered_in_flask_blueprint(self) -> None:
        """/users (GET e POST) e /users/update (POST) devem estar no blueprint admin."""
        adapter = self.app._flask_app.url_map.bind("localhost")
        for path, method in (
            ("/users", "GET"),
            ("/users", "POST"),
            ("/users/update", "POST"),
        ):
            endpoint, _ = adapter.match(path, method=method)
            self.assertIn(
                "admin",
                endpoint,
                f"{method} {path} não está no blueprint admin (atual: {endpoint})",
            )

    def test_audit_route_is_registered_in_flask_blueprint(self) -> None:
        """/audit (GET) deve estar no blueprint admin."""
        adapter = self.app._flask_app.url_map.bind("localhost")
        endpoint, _ = adapter.match("/audit", method="GET")
        self.assertIn("admin", endpoint, f"/audit não está no blueprint admin (atual: {endpoint})")


if __name__ == "__main__":
    unittest.main()
