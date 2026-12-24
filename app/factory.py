"""Flask app factory do strangler pattern: hooks de segurança, error handlers e blueprints."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING

from flask import Flask, Response, g, make_response, render_template, request

from app import web_security as ws
from app.config import (
    APP_ENABLE_ACCESS_LOGS,
    APP_TAGLINE,
    APP_TITLE,
    SESSION_COOKIE_NAME,
)
from app.logging_config import ACCESS_LOGGER_NAME, new_request_id, set_request_id
from app.services.auth_common import SESSION_STAGE_MFA_PENDING
from app.web_common import (
    APP_STYLES_ROUTE,
    BRAND_LOGO_ROUTE,
    CONFIRM_ACTION_SCRIPT_ROUTE,
    FREQUENCY_SHEET_SCRIPT_ROUTE,
    FREQUENCY_SHEET_STYLES_ROUTE,
    PATIENT_PHOTO_SCRIPT_ROUTE,
    PATIENT_PROCEDURES_SCRIPT_ROUTE,
)

if TYPE_CHECKING:
    from app.web import PresencaClinicaWebApp

APP_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"

# Assets estáticos servidos publicamente (logo, CSS, scripts) + utilitários.
_PUBLIC_ASSET_PATHS = frozenset(
    {
        BRAND_LOGO_ROUTE,
        APP_STYLES_ROUTE,
        CONFIRM_ACTION_SCRIPT_ROUTE,
        FREQUENCY_SHEET_STYLES_ROUTE,
        FREQUENCY_SHEET_SCRIPT_ROUTE,
        PATIENT_PHOTO_SCRIPT_ROUTE,
        PATIENT_PROCEDURES_SCRIPT_ROUTE,
        "/health",
        "/readyz",
        "/favicon.ico",
    }
)

# Rotas Flask-servidas que NÃO exigem sessão autenticada.
PUBLIC_FLASK_PATHS = frozenset({"/login", "/setup", "/__flask_health"}) | _PUBLIC_ASSET_PATHS

# Rotas do segundo fator: alcançáveis por uma sessão em "mfa_pending" (senha validada,
# TOTP ainda não). Não carregam permissões; só permitem concluir/confirmar o MFA.
MFA_FLASK_PATHS = frozenset({"/mfa", "/mfa/setup"})

# Caminhos onde a verificação de has_users → /setup é dispensada para evitar
# loop de redirect quando o banco está vazio (login precisa do CSS/logo).
SETUP_BYPASS_PATHS = frozenset({"/setup", "/__flask_health"}) | _PUBLIC_ASSET_PATHS

# Caminhos isentos da validação de Host (C-03) e do redirect HTTPS — health checks
# externos podem bater por IP sem cabeçalho Host institucional.
INFRA_BYPASS_PATHS = frozenset({"/health", "/readyz", "/favicon.ico"})


def _redirect(location: str) -> Response:
    """Resposta 303 com status em Title Case (Werkzeug normaliza para MAIÚSCULAS)."""
    resp = make_response("", 303)
    resp.status = "303 See Other"
    resp.headers["Location"] = location
    return resp


def _error_html(legacy_app: "PresencaClinicaWebApp", message: str, code: int, reason: str) -> Response:
    """Renderiza página de erro (shell deslogado) com status em Title Case."""
    status = f"{code} {reason}"
    body = render_template(
        "error.html", status=status, message=message,
        error_message=message, auth_session=None, active_path="",
    )
    response = make_response(body, code, {"Content-Type": "text/html; charset=utf-8"})
    response.status = status
    return response


def _rate_limit_response(
    legacy_app: "PresencaClinicaWebApp",
    environ: dict,
    cookie_jar: dict[str, str],
) -> Response | None:
    """Retorna 429 se o rate limit foi excedido, None se a requisição está liberada."""
    rate_limiter = getattr(legacy_app, "rate_limiter", None)
    if rate_limiter is None:
        return None
    decision = rate_limiter.check(
        source=ws.client_source(environ),
        session_token=cookie_jar.get(SESSION_COOKIE_NAME, ""),
        method=environ.get("REQUEST_METHOD", "GET"),
    )
    if decision.allowed:
        return None
    body = render_template(
        "error.html", status="429 Too Many Requests",
        message="Muitas requisições. Aguarde alguns instantes e tente novamente.",
        error_message="Muitas requisições. Aguarde alguns instantes e tente novamente.",
        auth_session=None, active_path="",
    )
    response = make_response(body, 429)
    # Werkzeug normaliza reason-phrase para MAIÚSCULAS; testes congelam Title Case.
    response.status = "429 Too Many Requests"
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    response.headers["Retry-After"] = str(max(1, int(decision.retry_after_seconds)))
    return response


def _check_host(
    legacy_app: "PresencaClinicaWebApp",
    environ: dict,
    is_local: bool,
    path: str,
) -> Response | None:
    """C-03: valida Host contra allowlist APP_PUBLIC_BASE_URL."""
    if not ws.APP_PUBLIC_BASE_URL_HOST or is_local or path in INFRA_BYPASS_PATHS:
        return None
    if ws.host_matches_public_base_url(environ):
        return None
    return _error_html(legacy_app, "Host não reconhecido para esta instalação.", 400, "Bad Request")


def _check_https(
    legacy_app: "PresencaClinicaWebApp",
    environ: dict,
    is_local: bool,
    path: str,
) -> Response | None:
    """C-03: redirect HTTPS quando APP_REQUIRE_HTTPS=true e request não é seguro."""
    if not ws.APP_REQUIRE_HTTPS or g.is_secure_request or is_local or path in INFRA_BYPASS_PATHS:
        return None
    return _redirect(ws.to_https_url(environ))


def _mfa_guard(legacy_app: "PresencaClinicaWebApp", path: str) -> Response | None:
    """Roteia sessões em ``mfa_pending`` para o fluxo de segundo fator.

    Uma sessão sem o segundo fator confirmado só pode tocar as rotas de MFA e os
    assets públicos (CSS/logo do shell). Qualquer outra rota é redirecionada para
    ``/mfa/setup`` (quando o usuário ainda não tem MFA) ou ``/mfa`` (quando já tem).
    """
    auth_session = g.auth_session
    if auth_session is None or auth_session.session.auth_stage != SESSION_STAGE_MFA_PENDING:
        return None
    # /logout fica acessível: quem parou no segundo fator precisa conseguir sair
    # e trocar de usuário (computador compartilhado de recepção) — o handler de
    # logout já valida o CSRF da própria sessão pendente.
    if path in MFA_FLASK_PATHS or path in _PUBLIC_ASSET_PATHS or path == "/logout":
        return None
    if not legacy_app.auth_service.is_mfa_enrolled(auth_session.user):
        return _redirect("/mfa/setup")
    return _redirect("/mfa")


def _check_setup_and_login(legacy_app: "PresencaClinicaWebApp", path: str) -> Response | None:
    """Replica as guardas de /setup e /login do dispatcher legado para rotas Flask-servidas."""
    has_users = legacy_app.auth_service.has_users()
    if not has_users:
        return None if path in SETUP_BYPASS_PATHS else _redirect("/setup")
    if path == "/setup":
        return _redirect("/" if g.auth_session else "/login")
    if g.auth_session is None and path not in PUBLIC_FLASK_PATHS:
        return _redirect("/login")
    return _mfa_guard(legacy_app, path)


def _before_request(legacy_app: "PresencaClinicaWebApp") -> Response | None:
    """Hook before_request: validações de host/HTTPS, rate limit, sessão e guardas de auth."""
    # Correlação de logs: gera o request_id e marca o início antes de qualquer guarda,
    # para que respostas curtas (429/redirect) também sejam rastreáveis.
    g.request_id = new_request_id()
    set_request_id(g.request_id)
    g._request_start = time.monotonic()
    environ = request.environ
    cookie_jar = ws.read_cookies(environ)
    g.is_secure_request = ws.is_secure_request(environ)
    g.client_source = ws.client_source(environ)
    is_local = ws.is_local_request(environ)
    path = request.path

    for guard in (
        _check_host(legacy_app, environ, is_local, path),
        _check_https(legacy_app, environ, is_local, path),
        _rate_limit_response(legacy_app, environ, cookie_jar),
    ):
        if guard is not None:
            return guard

    g.auth_session = legacy_app.auth_service.get_authenticated_session(
        cookie_jar.get(SESSION_COOKIE_NAME),
    )
    return _check_setup_and_login(legacy_app, path)


def _log_access(response: Response) -> None:
    """Emite o access log estruturado quando APP_ENABLE_ACCESS_LOGS está ligado.

    Carrega apenas metadados não sensíveis (método, rota, status, duração,
    request_id, origem e id numérico do ator) — nunca corpo, query ou PII.
    """
    if not APP_ENABLE_ACCESS_LOGS:
        return
    start = getattr(g, "_request_start", None)
    duration_ms = round((time.monotonic() - start) * 1000, 2) if start is not None else None
    auth_session = g.get("auth_session")
    actor_user_id = getattr(auth_session.user, "id", None) if auth_session else None
    logging.getLogger(ACCESS_LOGGER_NAME).info(
        "%s %s -> %s",
        request.method,
        request.path,
        response.status_code,
        extra={
            "http_method": request.method,
            "path": request.path,
            "http_status": response.status_code,
            "duration_ms": duration_ms,
            "request_id": getattr(g, "request_id", ""),
            "source": getattr(g, "client_source", ""),
            "actor_user_id": actor_user_id,
        },
    )


def _register_error_handlers(flask_app: Flask, legacy_app: "PresencaClinicaWebApp") -> None:
    """Registra error handlers HTML 400/403/404/500."""
    handlers = (
        (400, "Bad Request", "Solicitação inválida."),
        (403, "Forbidden", "Acesso negado."),
        (404, "Not Found", "Rota não encontrada."),
        (500, "Internal Server Error", "Falha interna. Consulte a equipe responsável."),
    )
    for code, reason, message in handlers:
        flask_app.register_error_handler(
            code,
            lambda _err, c=code, r=reason, m=message: _error_html(legacy_app, m, c, r),
        )


def create_flask_app(legacy_app: "PresencaClinicaWebApp") -> Flask:
    """Cria o Flask app; ``legacy_app`` fornece services e helpers durante a migração."""
    flask_app = Flask(
        __name__,
        template_folder=str(TEMPLATES_DIR),
        static_folder=str(STATIC_DIR),
    )
    # Acesso a services via current_app.config['LEGACY_APP']; vira injeção direta no Dia 9.
    flask_app.config["LEGACY_APP"] = legacy_app

    # Constantes disponíveis em todos os templates sem passar explicitamente.
    flask_app.jinja_env.globals.update(
        APP_TAGLINE=APP_TAGLINE,
        APP_TITLE=APP_TITLE,
        APP_STYLES_ROUTE=APP_STYLES_ROUTE,
        BRAND_LOGO_ROUTE=BRAND_LOGO_ROUTE,
        CONFIRM_ACTION_SCRIPT_ROUTE=CONFIRM_ACTION_SCRIPT_ROUTE,
        PATIENT_PHOTO_SCRIPT_ROUTE=PATIENT_PHOTO_SCRIPT_ROUTE,
        PATIENT_PROCEDURES_SCRIPT_ROUTE=PATIENT_PROCEDURES_SCRIPT_ROUTE,
    )

    @flask_app.context_processor
    def _inject_shell_context() -> dict:
        """Contexto padrão do shell (layout.html) derivado de g.auth_session.

        Valores explícitos passados em render_template têm precedência sobre estes
        (Flask reaplica o contexto original por cima dos context processors).
        """
        from app.web_support import role_label as _role_label

        auth_session = g.get("auth_session")

        def _can(permission: str) -> bool:
            return bool(
                auth_session
                and legacy_app.auth_service.has_permission(auth_session.user, permission)
            )

        return {
            "auth_session": auth_session,
            "role_label": _role_label(auth_session.user.role) if auth_session else "",
            "active_path": request.path,
            "flash_message": "",
            "error_message": "",
            "can_patients_edit": _can("patients:edit"),
            "can_patients_view": _can("patients:view"),
            "can_attendance_create": _can("attendance:create"),
            "can_records_view": _can("records:view"),
            "can_users_manage": _can("users:manage"),
            "can_audit_view": _can("audit:view"),
            "can_api_read": _can("api:read"),
        }

    flask_app.before_request(lambda: _before_request(legacy_app))

    @flask_app.after_request
    def _apply_security_headers(response: Response) -> Response:
        is_secure = getattr(g, "is_secure_request", ws.is_secure_request(request.environ))
        for name, value in ws.security_headers(is_secure_request=is_secure):
            response.headers.setdefault(name, value)
        request_id = getattr(g, "request_id", "")
        if request_id:
            response.headers.setdefault("X-Request-Id", request_id)
        _log_access(response)
        return response

    _register_error_handlers(flask_app, legacy_app)

    @flask_app.route("/__flask_health", methods=["GET"])
    def flask_health() -> tuple[str, int, dict[str, str]]:
        return ("flask-ok", 200, {"Content-Type": "text/plain; charset=utf-8"})

    from app.blueprints.auth import auth_bp  # noqa: E402 — import inside function keeps factory testável
    from app.blueprints.mfa import mfa_bp  # noqa: E402
    from app.blueprints.operations import operations_bp  # noqa: E402
    from app.blueprints.admin import admin_bp  # noqa: E402
    from app.blueprints.public import public_bp  # noqa: E402
    flask_app.register_blueprint(auth_bp)
    flask_app.register_blueprint(mfa_bp)
    flask_app.register_blueprint(operations_bp)
    flask_app.register_blueprint(admin_bp)
    flask_app.register_blueprint(public_bp)

    return flask_app
