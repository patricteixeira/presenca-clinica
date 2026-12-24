from __future__ import annotations

import logging
from typing import Any

from app.config import (
    APP_ENABLE_ACCESS_LOGS,
    APP_ENV,
    APP_HOST,
    APP_PORT,
    APP_PUBLIC_BASE_URL,
    APP_REQUIRE_HTTPS,
    RATE_LIMIT_SESSION_REQUESTS,
    RATE_LIMIT_SOURCE_REQUESTS,
    RATE_LIMIT_WINDOW_SECONDS,
    RATE_LIMIT_WRITE_SESSION_REQUESTS,
    RATE_LIMIT_WRITE_SOURCE_REQUESTS,
    APP_TLS_CERTFILE,
    APP_TLS_KEYFILE,
    APP_TITLE,
)
from app.factory import create_flask_app
from app.logging_config import APP_LOGGER_NAME, configure_logging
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
        # A ordem importa: autenticação e dados precisam existir antes da verificação final da trilha.
        self.auth_service.initialize_runtime()
        self.patient_service.initialize_runtime()
        self.attendance_service.initialize_runtime()
        self.audit_service.initialize_runtime()
        self.audit_service.require_runtime_secret_compatible()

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
        """Registra um evento de auditoria, quando possível."""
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


def _validate_runtime_environment() -> None:
    """Recusa subir a aplicação se a configuração crítica estiver inconsistente.

    Em particular, com APP_REQUIRE_HTTPS=true precisamos de APP_PUBLIC_BASE_URL definida
    para o redirect HTTPS não confiar em HTTP_HOST (C-03).
    """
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


def _serve_wsgi_app(app: PresencaClinicaWebApp, *, host: str, port: int) -> None:
    """Sobe o app WSGI com Waitress, evitando o runtime single-thread do wsgiref."""
    try:
        from waitress import serve
    except ImportError as error:  # pragma: no cover - depende do ambiente de instalação.
        raise RuntimeError(
            "Dependência waitress ausente. Instale com: pip install -r requirements.txt"
        ) from error

    serve(
        app,
        host=host,
        port=port,
        threads=8,
        connection_limit=100,
        channel_timeout=30,
        max_request_header_size=8192,
        max_request_body_size=262144,
        expose_tracebacks=False,
    )


def run_server(host: str = APP_HOST, port: int = APP_PORT) -> None:
    """Inicia o servidor WSGI com a configuração atual do ambiente de execução."""
    _validate_runtime_environment()
    configure_logging(app_env=APP_ENV, enable_access_logs=APP_ENABLE_ACCESS_LOGS)
    app = PresencaClinicaWebApp()
    # O servidor só sobe depois que banco, paths e auditoria forem validados.
    app.initialize_runtime()
    scheme = "https" if APP_REQUIRE_HTTPS else "http"
    logging.getLogger(APP_LOGGER_NAME).info(
        "%s disponível em %s://%s:%s", APP_TITLE, scheme, host, port
    )
    _serve_wsgi_app(app, host=host, port=port)


def run_from_environment() -> None:
    """Executa o servidor usando a configuração carregada do ambiente."""
    run_server(host=APP_HOST, port=APP_PORT)
