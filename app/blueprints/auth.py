"""Blueprint Flask das rotas de autenticação: login, logout, setup e reauth."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flask import Blueprint, Response, abort, current_app, g, make_response, render_template, request

from app import web_security as ws
from app import web_support
from app.config import APP_SETUP_ENABLED
from app.services.auth_service import SESSION_STAGE_ACTIVE
from app.web_render import error_response

if TYPE_CHECKING:
    from app.web import PresencaClinicaWebApp

auth_bp = Blueprint("auth", __name__)

_STATUS_MESSAGES: dict[str, str] = {
    "logged_out": "Sessão encerrada com sucesso.",
    "session_refreshed": "Sessão encerrada. Entre novamente com as políticas atualizadas.",
}


def _legacy() -> "PresencaClinicaWebApp":
    return current_app.config["LEGACY_APP"]


def _redirect_response(location: str, *, set_cookie: str | None = None) -> Response:
    """Resposta 303 sanitizada contra header injection."""
    safe_location = location or "/"
    if any(ord(c) < 32 or ord(c) == 127 for c in safe_location):
        safe_location = "/"
    response = make_response("", 303)
    # Werkzeug usa MAIÚSCULAS no reason-phrase; testes congelaram Title Case do legacy.
    response.status = "303 See Other"
    response.headers["Location"] = safe_location
    if set_cookie:
        response.headers["Set-Cookie"] = set_cookie
    return response


def _html_response(html: str, *, status: str = "200 OK", set_cookie: str | None = None) -> Response:
    """Resposta HTML com status e cookie opcionais; força Title Case no status."""
    response = make_response(html, int(status.split(" ", 1)[0]))
    response.status = status
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    if set_cookie:
        response.headers["Set-Cookie"] = set_cookie
    return response


def _generate_login_csrf() -> str:
    """Gera token CSRF anônimo para o formulário de login (A-04)."""
    return ws.generate_anonymous_csrf_token(_legacy().auth_service)


def _build_login_csrf_cookie(token: str) -> str:
    """Monta cookie do CSRF anônimo de login."""
    return ws.build_login_csrf_cookie(token, is_secure_request=g.is_secure_request)


def _validate_login_csrf(form_token: str) -> bool:
    """Valida par cookie+form do CSRF anônimo de login (A-04)."""
    return ws.validate_login_csrf(_legacy().auth_service, request.environ, form_token)


def _flash_from_status() -> str:
    """Resolve mensagem de status da query string da URL atual."""
    return _STATUS_MESSAGES.get(request.args.get("status", ""), "")


def _lockout_message(retry_after_seconds: int, *, action_label: str = "login") -> str:
    """Formata mensagem de bloqueio temporário."""
    if retry_after_seconds <= 0:
        return f"Muitas tentativas de {action_label}. Tente novamente mais tarde."
    minutes = max(1, (retry_after_seconds + 59) // 60)
    return f"Muitas tentativas de {action_label}. Tente novamente em aproximadamente {minutes} minuto(s)."


# ---------------------------------------------------------------------------
# /login
# ---------------------------------------------------------------------------

@auth_bp.route("/login", methods=["GET"])
def login_get() -> Response:
    """Renderiza a página de login com token CSRF anônimo (A-04)."""
    csrf_token = _generate_login_csrf()
    html = render_template(
        "auth/login.html",
        csrf_token=csrf_token,
        username="",
        flash_message=_flash_from_status(),
        error_message="",
    )
    return _html_response(html, set_cookie=_build_login_csrf_cookie(csrf_token))


@auth_bp.route("/login", methods=["POST"])
def login_post() -> Response:
    """Processa credenciais de login: valida CSRF anônimo, autentica e cria sessão."""
    legacy = _legacy()
    form = request.form
    csrf_token = form.get("csrf_token", "")
    username = form.get("username", "")

    # A-04: valida par cookie+form antes de processar qualquer credencial.
    if not _validate_login_csrf(csrf_token):
        legacy.audit_service.log_event(
            actor_user_id=None,
            action="security.csrf_invalid",
            entity_type="session",
            status="failure",
            route="/login",
            source=g.client_source,
            metadata={"reason_code": "login_csrf"},
        )
        rotated = _generate_login_csrf()
        html = render_template(
            "auth/login.html",
            csrf_token=rotated,
            username=username,
            flash_message="",
            error_message="Sessão de login expirou. Recarregue a página e tente novamente.",
        )
        return _html_response(html, status="403 Forbidden", set_cookie=_build_login_csrf_cookie(rotated))

    # Campos fora do contrato → 400.
    unexpected = sorted(f for f in form if f not in {"csrf_token", "username", "password"})
    if unexpected:
        rotated = _generate_login_csrf()
        html = render_template(
            "auth/login.html",
            csrf_token=rotated,
            username=username,
            flash_message="",
            error_message="O formulário contém campos não permitidos.",
        )
        return _html_response(html, status="400 Bad Request", set_cookie=_build_login_csrf_cookie(rotated))

    result = legacy.auth_service.authenticate(
        username=username,
        password=form.get("password", ""),
        source=g.client_source,
    )

    if result.status == "locked":
        legacy.audit_service.log_event(
            actor_user_id=None,
            action="security.login_throttled",
            entity_type="session",
            status="denied",
            route="/login",
            source=g.client_source,
            metadata={"reason_code": "lockout"},
        )
        html = render_template(
            "auth/login.html",
            csrf_token=csrf_token,
            username=username,
            flash_message="",
            error_message=_lockout_message(result.retry_after_seconds),
        )
        return _html_response(html, status="429 Too Many Requests", set_cookie=_build_login_csrf_cookie(csrf_token))

    if result.user is None:
        legacy.audit_service.log_event(
            actor_user_id=None,
            action="auth.login",
            entity_type="session",
            status="failure",
            route="/login",
            source=g.client_source,
            metadata={"reason_code": "invalid_credentials"},
        )
        html = render_template(
            "auth/login.html",
            csrf_token=csrf_token,
            username=username,
            flash_message="",
            error_message="Credenciais inválidas.",
        )
        return _html_response(html, status="401 Unauthorized", set_cookie=_build_login_csrf_cookie(csrf_token))

    # Senha válida cria apenas uma sessão "MFA pendente" (sem permissões); o acesso
    # pleno só é liberado após a confirmação do segundo fator em /mfa.
    stage = legacy.auth_service.initial_session_stage(result.user)
    token, session = legacy.auth_service.create_session(user=result.user, auth_stage=stage)
    legacy.audit_service.log_event(
        actor_user_id=result.user.id,
        action="auth.login",
        entity_type="session",
        entity_id=session.id,
        route="/login",
        source=g.client_source,
        metadata={"scope": stage},
    )
    next_path = "/mfa" if legacy.auth_service.is_mfa_enrolled(result.user) else "/mfa/setup"
    session_cookie = ws.build_session_cookie(token, is_secure_request=g.is_secure_request)
    return _redirect_response(next_path, set_cookie=session_cookie)


# ---------------------------------------------------------------------------
# /setup
# ---------------------------------------------------------------------------

@auth_bp.route("/setup", methods=["GET"])
def setup_get() -> Response:
    """Renderiza a configuração inicial (loopback apenas, uso único)."""
    if not APP_SETUP_ENABLED:
        abort(404)
    legacy = _legacy()
    if not ws.is_local_setup_request(request.environ):
        return error_response(
            "A configuração inicial só pode ser concluída localmente.",
            status="403 Forbidden",
        )
    setup_token = legacy.auth_service.create_setup_token(source=g.client_source)
    html = render_template(
        "auth/setup.html",
        setup_token=setup_token,
        username="",
        error_message="",
    )
    return _html_response(html)


@auth_bp.route("/setup", methods=["POST"])
def setup_post() -> Response:
    """Processa criação do primeiro administrador."""
    if not APP_SETUP_ENABLED:
        abort(404)
    legacy = _legacy()
    if not ws.is_local_setup_request(request.environ):
        abort(403)

    form = request.form
    username = form.get("username", "")

    unexpected = sorted(f for f in form if f not in {"setup_token", "username", "password"})
    if unexpected:
        setup_token = legacy.auth_service.create_setup_token(source=g.client_source)
        html = render_template(
            "auth/setup.html",
            setup_token=setup_token,
            username=username,
            error_message="O formulário contém campos não permitidos.",
        )
        return _html_response(html, status="400 Bad Request")

    if not legacy.auth_service.validate_setup_token(
        source=g.client_source,
        token=form.get("setup_token", ""),
    ):
        legacy.audit_service.log_event(
            actor_user_id=None,
            action="security.setup_token_invalid",
            entity_type="bootstrap",
            status="failure",
            route="/setup",
            source=g.client_source,
        )
        setup_token = legacy.auth_service.create_setup_token(source=g.client_source)
        html = render_template(
            "auth/setup.html",
            setup_token=setup_token,
            username=username,
            error_message=(
                "A página de configuração expirou, já foi utilizada ou não é mais válida. "
                "Recarregue e tente novamente."
            ),
        )
        return _html_response(html, status="400 Bad Request")

    try:
        user = legacy.auth_service.create_initial_admin(
            username=username,
            password=form.get("password", ""),
        )
    except ValueError as error:
        setup_token = legacy.auth_service.create_setup_token(source=g.client_source)
        html = render_template(
            "auth/setup.html",
            setup_token=setup_token,
            username=username,
            error_message=str(error),
        )
        return _html_response(html, status="400 Bad Request")

    # O admin recém-criado ainda não tem segundo fator: a sessão nasce "MFA pendente"
    # e o fluxo segue para o cadastro obrigatório do TOTP antes do acesso pleno.
    stage = legacy.auth_service.initial_session_stage(user)
    token, _ = legacy.auth_service.create_session(user=user, auth_stage=stage)
    legacy.audit_service.log_event(
        actor_user_id=user.id,
        action="user.bootstrap_admin",
        entity_type="user",
        entity_id=user.id,
        route="/setup",
        source=g.client_source,
    )
    session_cookie = ws.build_session_cookie(token, is_secure_request=g.is_secure_request)
    return _redirect_response("/mfa/setup", set_cookie=session_cookie)


# ---------------------------------------------------------------------------
# /reauth
# ---------------------------------------------------------------------------

@auth_bp.route("/reauth", methods=["GET"])
def reauth_get() -> Response:
    """Renderiza a página de reautenticação para sessão ativa."""
    auth_session = g.get("auth_session")
    if auth_session is None:
        abort(403)
    scope = web_support.sanitize_scope(request.args.get("scope", ""))
    next_path = web_support.sanitize_next_path(request.args.get("next", "/"))
    raw_target = (request.args.get("target_id") or "").strip()
    target_id = int(raw_target) if raw_target.isdigit() else 0
    html = render_template(
        "auth/reauth.html",
        csrf_token=auth_session.session.csrf_token,
        next_path=next_path,
        scope=scope,
        scope_label=web_support.reauth_scope_label(scope),
        target_id=target_id,
        reason="",
        error_message="",
    )
    return _html_response(html)


@auth_bp.route("/reauth", methods=["POST"])
def reauth_post() -> Response:
    """Processa a reautenticação por escopo."""
    auth_session = g.get("auth_session")
    if auth_session is None or auth_session.session.auth_stage != SESSION_STAGE_ACTIVE:
        abort(403)

    legacy = _legacy()
    form = request.form
    form_csrf = form.get("csrf_token", "")

    # Valida CSRF da sessão autenticada.
    if not legacy.auth_service.validate_csrf(auth_session.session, form_csrf):
        legacy.audit_service.log_event(
            actor_user_id=auth_session.user.id,
            action="security.csrf_invalid",
            entity_type="session",
            entity_id=auth_session.session.id,
            status="failure",
            route="/reauth",
            source=g.client_source,
        )
        abort(403)

    scope = web_support.sanitize_scope(form.get("scope", ""))
    next_path = web_support.sanitize_next_path(form.get("next", "/"))
    raw_target = (form.get("target_id", "") or "").strip()
    target_id = int(raw_target) if raw_target.isdigit() else 0
    reason = form.get("reason", "").strip()

    _REAUTH_ALLOWED = {"csrf_token", "next", "scope", "password", "reason", "target_id"}
    unexpected = sorted(f for f in form if f not in _REAUTH_ALLOWED)
    if unexpected:
        html = render_template(
            "auth/reauth.html",
            csrf_token=form_csrf,
            next_path=next_path,
            scope=scope,
            scope_label=web_support.reauth_scope_label(scope),
            target_id=target_id,
            reason=reason,
            error_message="O formulário contém campos não permitidos.",
        )
        return _html_response(html, status="400 Bad Request")

    if not scope:
        abort(400)

    if not web_support.is_valid_reason(reason):
        html = render_template(
            "auth/reauth.html",
            csrf_token=form_csrf,
            next_path=next_path,
            scope=scope,
            scope_label=web_support.reauth_scope_label(scope),
            target_id=target_id,
            reason=reason,
            error_message="Informe um motivo objetivo para liberar o acesso sensível.",
        )
        return _html_response(html, status="400 Bad Request")

    result = legacy.auth_service.authenticate_reauth(
        user=auth_session.user,
        password=form.get("password", ""),
        source=g.client_source,
    )

    if result.status == "locked":
        legacy.audit_service.log_event(
            actor_user_id=auth_session.user.id,
            action="security.reauth_throttled",
            entity_type="session",
            entity_id=auth_session.session.id,
            status="denied",
            route="/reauth",
            source=g.client_source,
            metadata={"scope": scope, "reason_code": "lockout"},
        )
        html = render_template(
            "auth/reauth.html",
            csrf_token=form_csrf,
            next_path=next_path,
            scope=scope,
            scope_label=web_support.reauth_scope_label(scope),
            target_id=target_id,
            reason=reason,
            error_message=_lockout_message(result.retry_after_seconds, action_label="reautenticação"),
        )
        return _html_response(html, status="429 Too Many Requests")

    if result.user is None:
        legacy.audit_service.log_event(
            actor_user_id=auth_session.user.id,
            action="auth.reauthenticated",
            entity_type="session",
            entity_id=auth_session.session.id,
            status="failure",
            route="/reauth",
            source=g.client_source,
            metadata={"scope": scope, "result": "invalid_password"},
        )
        html = render_template(
            "auth/reauth.html",
            csrf_token=form_csrf,
            next_path=next_path,
            scope=scope,
            scope_label=web_support.reauth_scope_label(scope),
            target_id=target_id,
            reason=reason,
            error_message="Senha inválida para reautenticação.",
        )
        return _html_response(html, status="401 Unauthorized")

    refreshed = legacy.auth_service.mark_session_reauthenticated(
        auth_session.session.id,
        scope=scope,
        reason=reason,
        target_id=target_id,
    )
    legacy.audit_service.log_event(
        actor_user_id=auth_session.user.id,
        action="auth.reauthenticated",
        entity_type="session",
        entity_id=auth_session.session.id,
        route="/reauth",
        source=g.client_source,
        metadata={
            "scope": scope,
            "reason_hash": refreshed.reauth_reason_hash if refreshed else "",
            "reason_length": len(reason),
            "result": "granted",
        },
    )
    return _redirect_response(next_path)


# ---------------------------------------------------------------------------
# /logout
# ---------------------------------------------------------------------------

@auth_bp.route("/logout", methods=["POST"])
def logout() -> Response:
    """Encerra sessão: valida CSRF, registra audit, limpa cookie."""
    legacy = _legacy()
    auth_session = g.get("auth_session")
    if auth_session is None:
        abort(403)

    form_csrf = request.form.get("csrf_token", "")
    if not legacy.auth_service.validate_csrf(auth_session.session, form_csrf):
        legacy.audit_service.log_event(
            actor_user_id=auth_session.user.id,
            action="security.csrf_invalid",
            entity_type="session",
            entity_id=auth_session.session.id,
            status="failure",
            route="/logout",
            source=g.client_source,
        )
        abort(403)

    unexpected_fields = sorted(field for field in request.form if field != "csrf_token")
    if unexpected_fields:
        abort(400)

    legacy.auth_service.destroy_session(auth_session.token)
    legacy.audit_service.log_event(
        actor_user_id=auth_session.user.id,
        action="auth.logout",
        entity_type="session",
        entity_id=auth_session.session.id,
        status="success",
        route="/logout",
        source=g.client_source,
    )

    delete_cookie = ws.build_session_cookie("", is_secure_request=g.is_secure_request, delete=True)
    return _redirect_response("/login?status=logged_out", set_cookie=delete_cookie)
