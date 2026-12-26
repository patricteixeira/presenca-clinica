from __future__ import annotations

from ipaddress import ip_address
import logging
import os
from pathlib import Path
from urllib.parse import unquote
from typing import Any

from app.config import (
    APP_ALLOW_MOCK_BIOMETRICS,
    APP_ALLOW_PLAINTEXT_AT_REST,
    APP_BIOMETRIC_PROVIDER,
    APP_ENABLE_ACCESS_LOGS,
    APP_ENCRYPT_DATA_AT_REST,
    APP_FORCE_COOKIE_SECURE,
    APP_SECRET_KEY,
    APP_TRUST_PROXY_HEADERS,
    valid_production_key,
    APP_SETUP_ENABLED,
    APP_ENV,
    APP_HOST,
    APP_PORT,
    APP_PUBLIC_BASE_URL,
    APP_REQUIRE_HTTPS,
    SESSION_IDLE_MINUTES,
    SESSION_ABSOLUTE_MINUTES,
    REAUTH_WINDOW_MINUTES,
    RATE_LIMIT_SESSION_REQUESTS,
    RATE_LIMIT_SOURCE_REQUESTS,
    RATE_LIMIT_WINDOW_SECONDS,
    RATE_LIMIT_WRITE_SESSION_REQUESTS,
    RATE_LIMIT_WRITE_SOURCE_REQUESTS,
    APP_TLS_CERTFILE,
    APP_TLS_KEYFILE,
    APP_TITLE,
)
from app.database import POOL_MAX_SIZE, require_restricted_database, validate_production_dsn
from app.factory import create_flask_app
from app.logging_config import APP_LOGGER_NAME, configure_logging
from app.services import access_policy
from app.services.software_inventory import require_versions
from app.services.attendance_service import AttendanceService
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService
from app.services.rate_limiter import InMemoryRateLimiter
from app.services.patient_service import PatientService


class PresencaClinicaWebApp:
    """Aplicação web Presença Clínica: adaptador WSGI fino sobre o app Flask interno.

    Mantém apenas o ciclo de vida (services, inicialização, auditoria) e delega todo o
    roteamento/renderização aos blueprints Flask (``app/blueprints``) e templates Jinja.
    Não há mais composição de mixins HTTP.
    """

    def __init__(
        self,
        *,
        patient_service: PatientService | None = None,
        attendance_service: AttendanceService | None = None,
        auth_service: AuthService | None = None,
        audit_service: AuditService | None = None,
        rate_limiter: InMemoryRateLimiter | None = None,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.patient_service = patient_service or PatientService()
        self.attendance_service = attendance_service or AttendanceService()
        self.auth_service = auth_service or AuthService()
        self.audit_service = audit_service or AuditService(
            database_path=self.auth_service.database_path,
            secret_key=self.auth_service.secret_key,
        )
        self.rate_limiter = rate_limiter or InMemoryRateLimiter(
            secret_key=self.auth_service.secret_key,
            window_seconds=RATE_LIMIT_WINDOW_SECONDS,
            source_limit=RATE_LIMIT_SOURCE_REQUESTS,
            session_limit=RATE_LIMIT_SESSION_REQUESTS,
            write_source_limit=RATE_LIMIT_WRITE_SOURCE_REQUESTS,
            write_session_limit=RATE_LIMIT_WRITE_SESSION_REQUESTS,
        )
        # Flask app interno usado pelo strangler pattern. Cada requisição consulta
        # url_map para decidir entre servir via Flask (rota migrada) ou cair no
        # Flask interno: roteia e renderiza todas as rotas via blueprints + Jinja.
        self._flask_app = create_flask_app(self)

    def __call__(self, environ: dict[str, Any], start_response):
        """Delega a requisição WSGI ao app Flask interno."""
        return self._flask_app.wsgi_app(environ, start_response)

    def initialize_runtime(self) -> None:
        """Inicializa o runtime web e valida a compatibilidade da trilha antes de aceitar requisições."""
        if APP_ENV == "production":
            validate_production_dsn(os.getenv("PRESENCA_DATABASE_URL", ""))
        if APP_ENV == "production" or os.getenv("APP_SCHEMA_PREPARED", "").lower() == "true":
            self._start_restricted()
            return
        # A ordem importa: autenticação e dados precisam existir antes da verificação final da trilha.
        self.auth_service.initialize_runtime()
        self.patient_service.initialize_runtime()
        self.attendance_service.initialize_runtime()
        self.audit_service.initialize_runtime()
        self.audit_service.require_runtime_secret_compatible()

    def _start_restricted(self) -> None:
        forbidden = ("APP_ADMIN_PASSWORD", "POSTGRES_PASSWORD", "APP_TEST_DATABASE_URL",
                     "PGPASSWORD", "PGPASSFILE", "APP_BACKUP_KEY", "PRESENCA_RESTORE_URL")
        if any(os.getenv(key) for key in forbidden):
            raise RuntimeError("O processo web não deve receber credenciais administrativas ou de teste.")
        fingerprint = require_restricted_database(self.auth_service.database_path)
        self.audit_service.verify_prepared_runtime(fingerprint)
        if not self.auth_service.has_users():
            raise RuntimeError("Crie o primeiro administrador durante a preparação do banco.")

    def _audit(
        self,
        *,
        actor_user_id: int | None,
        action: str,
        path: str,
        source: str,
        entity_type: str = "",
        entity_id: int | None = None,
        status: str = "success",
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Registra o evento da operação web."""
        self.audit_service.log_event(
            actor_user_id=actor_user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            status=status,
            route=path,
            source=source,
            metadata=metadata,
        )


def _validate_production() -> None:
    """A instância pública não aceita exceções de desenvolvimento."""
    profile = os.getenv("APP_TERMINAL_PROFILE", "desktop")
    required = {
        "APP_TERMINAL_PROFILE": profile in ("desktop", "mobile"),
        "APP_REQUIRE_HTTPS": APP_REQUIRE_HTTPS,
        "APP_DB_POOL_MAX_SIZE": POOL_MAX_SIZE >= 10,
        "SESSION_IDLE_MINUTES": 0 < SESSION_IDLE_MINUTES <= (2 if profile == "mobile" else 15),
        "SESSION_ABSOLUTE_MINUTES": SESSION_IDLE_MINUTES <= SESSION_ABSOLUTE_MINUTES <= 240,
        "REAUTH_WINDOW_MINUTES": 0 < REAUTH_WINDOW_MINUTES <= 10,
        "RATE_LIMIT_WINDOW_SECONDS": RATE_LIMIT_WINDOW_SECONDS > 0,
        "RATE_LIMIT_SOURCE_REQUESTS": RATE_LIMIT_SOURCE_REQUESTS > 0,
        "RATE_LIMIT_SESSION_REQUESTS": RATE_LIMIT_SESSION_REQUESTS > 0,
        "RATE_LIMIT_WRITE_SOURCE_REQUESTS": RATE_LIMIT_WRITE_SOURCE_REQUESTS > 0,
        "RATE_LIMIT_WRITE_SESSION_REQUESTS": RATE_LIMIT_WRITE_SESSION_REQUESTS > 0,
        "APP_FORCE_COOKIE_SECURE": APP_FORCE_COOKIE_SECURE,
        "APP_SECRET_KEY": valid_production_key(APP_SECRET_KEY),
        "APP_TRUST_PROXY_HEADERS": not APP_TRUST_PROXY_HEADERS,
        "APP_ENCRYPT_DATA_AT_REST": APP_ENCRYPT_DATA_AT_REST,
        "APP_SETUP_ENABLED": not APP_SETUP_ENABLED,
        "APP_ALLOW_MOCK_BIOMETRICS": not APP_ALLOW_MOCK_BIOMETRICS,
        "APP_ALLOW_PLAINTEXT_AT_REST": not APP_ALLOW_PLAINTEXT_AT_REST,
        "APP_BIOMETRIC_PROVIDER": bool(APP_BIOMETRIC_PROVIDER.strip()),
    }
    invalid = [key for key, allowed in required.items() if not allowed]
    if invalid:
        raise RuntimeError("Configuração inválida em produção. Revise " + ", ".join(invalid))


def _validate_runtime_environment() -> None:
    """Recusa subir a aplicação se a configuração crítica estiver inconsistente.

    Em particular, com APP_REQUIRE_HTTPS=true precisamos de APP_PUBLIC_BASE_URL definida
    para o redirect HTTPS não confiar em HTTP_HOST (C-03).
    """
    if APP_ENV not in {"development", "test", "production"}:
        raise RuntimeError("APP_ENV deve ser development, test ou production.")
    if APP_ENV == "production":
        _validate_production()
    if APP_TLS_CERTFILE or APP_TLS_KEYFILE:
        raise RuntimeError(
            "APP_TLS_CERTFILE/APP_TLS_KEYFILE não são suportadas pelo runtime Waitress. "
            "Termine TLS no proxy/IIS/nginx e configure APP_REQUIRE_HTTPS=true "
            "com APP_PUBLIC_BASE_URL."
        )
    if APP_REQUIRE_HTTPS and not APP_PUBLIC_BASE_URL:
        raise RuntimeError(
            "APP_REQUIRE_HTTPS=true exige APP_PUBLIC_BASE_URL definida "
            "(ex.: APP_PUBLIC_BASE_URL=https://presenca.example.test). "
            "Sem isso, o redirect HTTPS confiaria no header Host enviado pelo cliente."
        )
    if APP_REQUIRE_HTTPS and not APP_PUBLIC_BASE_URL.startswith("https://"):
        raise RuntimeError(
            "APP_REQUIRE_HTTPS=true exige APP_PUBLIC_BASE_URL com https://."
        )


def private_gateway(application):
    """Usado exclusivamente no socket Unix privado do terminador local autenticado."""
    def request_from_gateway(environ, start_response):
        try:
            address = str(ip_address(environ.get("HTTP_X_PC_CLIENT_IP", "")))
        except ValueError:
            start_response("403 Forbidden", [("Cache-Control", "no-store")])
            return [b"Acesso negado."]
        environ.pop("HTTP_X_FORWARDED_FOR", None)
        environ.pop("HTTP_X_FORWARDED_PROTO", None)
        environ["REMOTE_ADDR"] = address
        environ["wsgi.url_scheme"] = "https"
        environ["SSL_CLIENT_VERIFY"] = environ.pop("HTTP_X_PC_CLIENT_VERIFY", "")
        environ["SSL_CLIENT_CERT"] = unquote(environ.pop("HTTP_X_PC_CLIENT_CERT", ""))
        return application(environ, start_response)

    return request_from_gateway


def _gateway_socket() -> str:
    location = Path(os.environ.get("APP_GATEWAY_SOCKET", ""))
    if os.name != "posix" or not location.is_absolute() or not location.parent.is_dir():
        raise RuntimeError("APP_GATEWAY_SOCKET exige socket Unix privado ou um conector WSGI nativo autenticado.")
    parent = location.parent.stat()
    if parent.st_mode & 0o027 or parent.st_uid != os.geteuid() or location.is_symlink():
        raise RuntimeError("APP_GATEWAY_SOCKET exige pasta própria e privada, sem escrita do grupo.")
    return str(location)


def _serve_wsgi_app(app: PresencaClinicaWebApp, *, host: str, port: int) -> None:
    """Sobe o app WSGI com Waitress, evitando o runtime single-thread do wsgiref."""
    try:
        from waitress import serve
    except ImportError as error:  # pragma: no cover - depende do ambiente de instalação.
        raise RuntimeError(
            "Dependência waitress ausente. Instale com: pip install -r requirements.txt"
        ) from error

    target = app
    binding: dict[str, Any] = {"host": host, "port": port}
    if APP_ENV == "production":
        target = private_gateway(app)
        binding = {"unix_socket": _gateway_socket(), "unix_socket_perms": "660"}
    serve(
        target,
        **binding,
        threads=8,
        connection_limit=100,
        channel_timeout=30,
        max_request_header_size=8192,
        max_request_body_size=262144,
        expose_tracebacks=False,
    )


def create_wsgi_application() -> PresencaClinicaWebApp:
    """Também exige as verificações de inicialização no conector WSGI nativo."""
    _validate_runtime_environment()
    if APP_ENV == "production":
        access_policy.require_inventory()
        require_versions()
    configure_logging(app_env=APP_ENV, enable_access_logs=APP_ENABLE_ACCESS_LOGS or APP_ENV == "production")
    app = PresencaClinicaWebApp()
    app.initialize_runtime()
    return app


def run_server(host: str = APP_HOST, port: int = APP_PORT) -> None:
    """Inicia o servidor WSGI com a configuração atual do ambiente de execução."""
    app = create_wsgi_application()
    scheme = "https" if APP_REQUIRE_HTTPS else "http"
    address = "socket privado" if APP_ENV == "production" else f"{scheme}://{host}:{port}"
    logging.getLogger(APP_LOGGER_NAME).info("Iniciando %s em %s", APP_TITLE, address)
    _serve_wsgi_app(app, host=host, port=port)


def run_from_environment() -> None:
    """Executa o servidor usando a configuração carregada do ambiente."""
    run_server(host=APP_HOST, port=APP_PORT)
