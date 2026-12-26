"""Flask app factory do strangler pattern: hooks de segurança, error handlers e blueprints."""

from __future__ import annotations

import hmac
import json
import logging
import os
import re
import secrets
import time
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import unquote_to_bytes

from flask import Flask, Response, abort, current_app, g, make_response, render_template, request

from werkzeug.exceptions import HTTPException
from psycopg import OperationalError
from psycopg_pool import PoolTimeout, TooManyRequests

from app import web_security as ws
from app.web_support import int_or_none
from app.config import (
    APP_ENABLE_ACCESS_LOGS,
    APP_ENV,
    SESSION_IDLE_MINUTES,
    APP_TAGLINE,
    APP_TITLE,
    MAX_FORM_BYTES,
    SESSION_COOKIE_NAME,
)
from app.logging_config import ACCESS_LOGGER_NAME, APP_LOGGER_NAME, new_request_id, set_request_id
from app.services import terminal
from app.services.request_capacity import RequestCapacity
from app.services.two_factor import ClockUnavailable
from app.services.auth_common import ROLE_ADMIN, SESSION_STAGE_MFA_PENDING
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
        "/static/session-cleanup.js",
        "/static/browser-check.js",
        "/health",
        "/readyz",
        "/favicon.ico",
    }
)

# Rotas Flask-servidas que NÃO exigem sessão autenticada.
PUBLIC_FLASK_PATHS = frozenset({"/recover", "/login", "/setup", "/__flask_health"}) | _PUBLIC_ASSET_PATHS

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
    if not ws.APP_PUBLIC_BASE_URL_HOST or (is_local and APP_ENV != "production") or path in INFRA_BYPASS_PATHS:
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
    if not ws.APP_REQUIRE_HTTPS or g.is_secure_request or path in INFRA_BYPASS_PATHS:
        return None
    if path.startswith("/api/") or request.method not in {"GET", "HEAD"}:
        return _error_html(legacy_app, "Conexão segura obrigatória.", 403, "Forbidden")
    if is_local and APP_ENV != "production":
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


def _reserve_capacity() -> None:
    expensive = request.method == "POST" or request.path.endswith(("/frequency-sheet", "/mfa/setup", "/audit"))
    if not expensive or request.path in ("/logout", "/csp-report"):
        return
    slots = current_app.extensions["request_capacity"]
    if not slots.reserve(g.client_source):
        abort(503)
    g.capacity_source = g.client_source


def _release_capacity(_error) -> None:
    set_request_id("")
    source = g.pop("capacity_source", None)
    if source is not None:
        current_app.extensions["request_capacity"].release(source)


def _require_device(path: str) -> None:
    if APP_ENV != "production" or not g.auth_session:
        return
    if path in _PUBLIC_ASSET_PATHS or path == "/logout":
        return
    privileged = g.auth_session.user.role == ROLE_ADMIN or path in ("/users", "/audit") or path.startswith("/users/")
    if privileged and not terminal.compliant(g.device_id, g.auth_session.user.id, time.time()):
        logging.getLogger(APP_LOGGER_NAME).warning("Acesso recusado pela política de terminais")
        abort(403)


def _monitoring(path: str, environ: dict) -> bool:
    if APP_ENV != "production" or path not in ("/health", "/readyz", "/__flask_health"):
        return False
    fingerprint = terminal.certificate_id(environ)
    allowed = {item.strip().lower() for item in os.getenv("APP_MONITOR_CERT_IDS", "").split(",")}
    if path == "/__flask_health" or not fingerprint or fingerprint not in allowed:
        abort(404)
    if request.method not in ("GET", "HEAD"):
        abort(405)
    return True


def _before_request(legacy_app: "PresencaClinicaWebApp") -> Response | None:
    """Hook before_request: validações de host/HTTPS, rate limit, sessão e guardas de auth."""
    # Correlação de logs: gera o request_id e marca o início antes de qualquer guarda,
    # para que respostas curtas (429/redirect) também sejam rastreáveis.
    g.csp_nonce = secrets.token_urlsafe(24)
    g.request_id = new_request_id()
    set_request_id(g.request_id)
    g._request_start = time.monotonic()
    _filter_request_body()
    environ = request.environ
    cookie_jar = ws.read_cookies(environ)
    g.is_secure_request = ws.is_secure_request(environ)
    g.client_source = ws.client_source(environ)
    is_local = ws.is_local_request(environ)
    path = request.path
    if _monitoring(path, environ):
        return None

    for guard in (
        _check_host(legacy_app, environ, is_local, path),
        _check_https(legacy_app, environ, is_local, path),
        _rate_limit_response(legacy_app, environ, cookie_jar),
    ):
        if guard is not None:
            return guard

    if request.method not in ("GET", "HEAD", "POST"):
        abort(405)
    if request.endpoint == "static" and path not in _PUBLIC_ASSET_PATHS:
        abort(404)
    if path == "/csp-report":
        return _csp_report()
    _reserve_capacity()
    g.device_id = terminal.certificate_id(environ) if APP_ENV == "production" else ""
    source = g.client_source if APP_ENV == "production" else ""
    agent = request.headers.get("User-Agent", "")
    g.context_hash = legacy_app.auth_service.security.sign_value(f"context|{source}|{g.device_id}|{agent}")
    if path == "/session/status":
        return _session_status(legacy_app, cookie_jar)
    g.auth_session = legacy_app.auth_service.get_authenticated_session(
        cookie_jar.get(SESSION_COOKIE_NAME),
    )
    if g.auth_session and not hmac.compare_digest(g.auth_session.session.context_hash, g.context_hash):
        legacy_app.auth_service.destroy_session(cookie_jar.get(SESSION_COOKIE_NAME))
        legacy_app.auth_service.controls.notify(g.auth_session.user.id, "Sessão encerrada por mudança de contexto.")
        g.auth_session = None
    _require_device(path)
    return _check_setup_and_login(legacy_app, path)


def _session_status(legacy_app, cookies: dict) -> Response:
    if request.method != "GET":
        abort(405)
    valid = legacy_app.auth_service.sessions.is_current(
        cookies.get(SESSION_COOKIE_NAME, ""), request.headers.get("X-Session-Check", ""), g.context_hash
    )
    return Response(status=204 if valid else 401)


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _csp_report() -> Response:
    """Aceita apenas o formato do navegador e descarta até os campos internos."""
    if request.method != "POST":
        abort(405)
    if request.mimetype != "application/csp-report" or request.query_string:
        abort(400)
    if request.content_length is None or request.content_length > 4096:
        abort(413)
    try:
        report = json.loads(request.get_data(cache=False).decode("utf-8"), object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        abort(400)
    if not isinstance(report, dict) or list(report) != ["csp-report"] or not isinstance(report["csp-report"], dict):
        abort(400)
    logging.getLogger(APP_LOGGER_NAME).warning("Violação de CSP comunicada pelo navegador")
    return Response(status=204)


_READ_ROUTES = frozenset({
    "/", "/patients", "/patients/new", "/patients/search", "/attendance", "/records",
    "/patients/<int:patient_id>/attendance", "/patients/<int:patient_id>/history",
    "/patients/<int:patient_id>/frequency-sheet",
    "/api/patients", "/api/patients/search", "/api/records",
})


def _audit_read(legacy_app: "PresencaClinicaWebApp", response: Response) -> None:
    """Registra escopo da consulta sem copiar o termo de busca ou o conteúdo."""
    route = request.url_rule.rule if request.url_rule else ""
    auth = g.get("auth_session")
    if not auth or response.status_code != 200 or route not in _READ_ROUTES:
        return
    entity_type, target = g.get("read_target", ("patient", (request.view_args or {}).get("patient_id")))
    legacy_app._audit(actor_user_id=auth.user.id, action="clinical.read", path=route,
                      source=g.client_source, entity_type=entity_type if target else "collection", entity_id=target)


def _outcome(status: int) -> str:
    if status >= 500:
        return "error"
    if status >= 400:
        return "refused"
    if status >= 300:
        return "redirect"
    return "success"


def _log_access(response: Response) -> None:
    """Emite o access log estruturado quando APP_ENABLE_ACCESS_LOGS está ligado.

    Carrega apenas metadados não sensíveis (método, rota, status, duração,
    request_id, origem e id numérico do ator) — nunca corpo, query ou PII.
    """
    if not APP_ENABLE_ACCESS_LOGS and APP_ENV != "production":
        return
    start = getattr(g, "_request_start", None)
    duration_ms = round((time.monotonic() - start) * 1000, 2) if start is not None else None
    auth_session = g.get("auth_session")
    actor_user_id = getattr(auth_session.user, "id", None) if auth_session else None
    route = request.url_rule.rule if request.url_rule is not None else "<sem-rota>"
    integrity = current_app.config["LEGACY_APP"].audit_service.integrity
    logging.getLogger(ACCESS_LOGGER_NAME).log(
        logging.WARNING if response.status_code >= 400 else logging.INFO,
        "%s %s -> %s",
        request.method,
        route,
        response.status_code,
        extra={
            "http_method": request.method,
            "path": route,
            "http_status": response.status_code,
            "outcome": _outcome(response.status_code),
            "permissions": g.get("permissions", {}),
            "duration_ms": duration_ms,
            "request_id": getattr(g, "request_id", ""),
            "source_hash": integrity.hash_source(getattr(g, "client_source", "")),
            "actor_user_id": actor_user_id,
        },
    )


def _register_error_handlers(flask_app: Flask, legacy_app: "PresencaClinicaWebApp") -> None:
    """Registra error handlers HTML 400/403/404/500."""
    flask_app.register_error_handler(
        PermissionError, lambda _: _error_html(legacy_app, "Acesso negado.", 403, "Forbidden")
    )

    @flask_app.errorhandler(503)
    @flask_app.errorhandler(ClockUnavailable)
    @flask_app.errorhandler(OperationalError)
    @flask_app.errorhandler(PoolTimeout)
    @flask_app.errorhandler(TooManyRequests)
    def busy(_error):
        return Response("Serviço temporariamente indisponível.", status=503, headers={"Retry-After": "5"})

    @flask_app.errorhandler(Exception)
    def unexpected_error(error):
        if isinstance(error, HTTPException):
            return error
        logging.getLogger(APP_LOGGER_NAME).error("Falha interna (%s)", type(error).__name__)
        try:
            return _error_html(legacy_app, "Falha interna. Consulte a equipe responsável.", 500, "Internal Server Error")
        except Exception:
            return Response("Falha interna.", status=500, mimetype="text/plain")

    handlers = (
        (400, "Bad Request", "Solicitação inválida."),
        (413, "Content Too Large", "O formulário excede o limite permitido."),
        (403, "Forbidden", "Acesso negado."),
        (405, "Method Not Allowed", "Método não permitido."),
        (429, "Too Many Requests", "Muitas tentativas. Aguarde antes de tentar novamente."),
        (404, "Not Found", "Rota não encontrada."),
        (500, "Internal Server Error", "Falha interna. Consulte a equipe responsável."),
    )
    for code, reason, message in handlers:
        flask_app.register_error_handler(
            code,
            lambda _err, c=code, r=reason, m=message: _error_html(legacy_app, m, c, r),
        )


def _require_encoded_utf8(raw: bytes) -> None:
    """Valida os octetos originais. Apenas o parser de formulário fornece valores à aplicação."""
    if re.search(rb"%(?![A-Fa-f0-9]{2})", raw):
        abort(400)
    try:
        unquote_to_bytes(raw).decode("utf-8")
    except UnicodeDecodeError:
        abort(400)


def _filter_request_body() -> None:
    if request.headers.get("Content-Encoding", "identity").lower() != "identity":
        abort(415)
    if request.method in ("GET", "HEAD") and (request.content_length or request.headers.get("Transfer-Encoding")):
        abort(400)


def _validate_http_input() -> None:
    """Recusa ambiguidades antes da validação específica de cada operação."""
    if len(request.path.encode("utf-8")) + len(request.query_string) + bool(request.query_string) > 2048:
        abort(400)
    _require_encoded_utf8(request.query_string)
    args = request.args
    if "callback" in args:
        abort(400)
    if len(args) > 16 or any(len(values) != 1 for _, values in args.lists()):
        abort(400)
    if any(len(key) > 64 or len(value) > 512 or "\x00" in key + value for key, value in args.items()):
        abort(400)
    if "page" in args and not _valid_page(args["page"]):
        abort(400)
    if any(isinstance(value, int) and not 1 <= value <= 2_147_483_647 for value in (request.view_args or {}).values()):
        abort(400)
    if "q" in args and request.path.startswith(("/patients", "/api/patients")):
        abort(400)


def _valid_page(raw: str) -> bool:
    return raw.isascii() and raw.isdecimal() and len(raw) <= 7 and 1 <= int(raw) <= 1_000_000


def _validate_unit(raw: str) -> None:
    if not raw or raw == "0" or not g.auth_session or g.auth_session.user.role != ROLE_ADMIN:
        return
    unit_id = int_or_none(raw)
    if unit_id is None:
        abort(400)
    unit = current_app.config["LEGACY_APP"].auth_service.get_unit(unit_id)
    if not unit or not unit.is_active:
        abort(400)


def _validate_post() -> None:
    """Aceita só os formulários simples usados pelo sistema."""
    if request.method != "POST":
        return
    if request.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}:
        abort(403)
    if request.mimetype != "application/x-www-form-urlencoded":
        abort(400)
    _require_encoded_utf8(request.get_data(cache=True))
    if APP_ENV == "production" and request.form.get("biometric_sample"):
        abort(403)
    if len(request.form) > 64 or set(request.form).intersection(request.args):
        abort(400)
    if any(len(values) != 1 for _, values in request.form.lists()):
        abort(400)
    if any(len(key) > 64 or "\x00" in key + value for key, value in request.form.items()):
        abort(400)
    _validate_unit(request.form.get("unit_id", "").strip())


def _notice(legacy_app, auth_session) -> str:
    if not auth_session or request.path not in ("/", "/account") or auth_session.session.auth_stage != "active":
        return ""
    return legacy_app.auth_service.controls.notice(auth_session.user.id)


def create_flask_app(legacy_app: "PresencaClinicaWebApp") -> Flask:
    """Cria o Flask app; ``legacy_app`` fornece services e helpers durante a migração."""
    flask_app = Flask(
        __name__,
        template_folder=str(TEMPLATES_DIR),
        static_folder=str(STATIC_DIR),
    )
    flask_app.config.update(DEBUG=False, MAX_CONTENT_LENGTH=MAX_FORM_BYTES, MAX_FORM_MEMORY_SIZE=MAX_FORM_BYTES)
    flask_app.config["LEGACY_APP"] = legacy_app
    flask_app.extensions["request_capacity"] = RequestCapacity()
    flask_app.teardown_request(_release_capacity)

    # Constantes disponíveis em todos os templates sem passar explicitamente.
    flask_app.jinja_env.globals.update(
        SESSION_IDLE_MINUTES=SESSION_IDLE_MINUTES,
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
            "security_notice": _notice(legacy_app, auth_session),
            "allow_manual_sample": APP_ENV != "production",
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
        }

    flask_app.before_request(lambda: _before_request(legacy_app))
    flask_app.before_request(_validate_http_input)
    flask_app.before_request(_validate_post)

    @flask_app.after_request
    def _apply_security_headers(response: Response) -> Response:
        is_secure = getattr(g, "is_secure_request", ws.is_secure_request(request.environ))
        for name, value in ws.security_headers(is_secure_request=is_secure, nonce=g.get("csp_nonce", "")):
            response.headers.setdefault(name, value)
        response.headers["Cache-Control"] = "no-store, max-age=0"
        response.headers["Surrogate-Control"] = "no-store"
        response.headers["CDN-Cache-Control"] = "no-store"
        request_id = getattr(g, "request_id", "")
        if request_id:
            response.headers.setdefault("X-Request-Id", request_id)
        _audit_read(legacy_app, response)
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
