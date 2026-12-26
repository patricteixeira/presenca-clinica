"""Blueprint Flask das rotas de autenticação: login, logout, setup e reauth."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flask import Blueprint, Response, abort, current_app, g, render_template, request

from app import web_security as ws
from app import web_support
from app.database import business_transaction
from app.config import APP_SETUP_ENABLED
from app.services.auth_service import SESSION_STAGE_ACTIVE
from app.web_render import error_response, html_response, redirect_response

if TYPE_CHECKING:
    from app.web import PresencaClinicaWebApp

auth_bp = Blueprint("auth", __name__)

_STATUS_MESSAGES: dict[str, str] = {
    "password_changed": "Senha alterada. Entre novamente com a nova senha.",
    "logged_out": "Sessão encerrada com sucesso.",
    "session_refreshed": "Sessão encerrada. Entre novamente com as políticas atualizadas.",
}


def _legacy() -> "PresencaClinicaWebApp":
    return current_app.config["LEGACY_APP"]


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
    return html_response(html, set_cookie=_build_login_csrf_cookie(csrf_token))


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
            username="",
            flash_message="",
            error_message="Sessão de login expirou. Recarregue a página e tente novamente.",
        )
        return html_response(html, status="403 Forbidden", set_cookie=_build_login_csrf_cookie(rotated))

    # Campos fora do contrato → 400.
    unexpected = sorted(f for f in form if f not in {"csrf_token", "username", "password"})
    if unexpected:
        rotated = _generate_login_csrf()
        html = render_template(
            "auth/login.html",
            csrf_token=rotated,
            username="",
            flash_message="",
            error_message="O formulário contém campos não permitidos.",
        )
        return html_response(html, status="400 Bad Request", set_cookie=_build_login_csrf_cookie(rotated))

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
            username="",
            flash_message="",
            error_message=_lockout_message(result.retry_after_seconds),
        )
        return html_response(html, status="429 Too Many Requests", set_cookie=_build_login_csrf_cookie(csrf_token))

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
            username="",
            flash_message="",
            error_message="Credenciais inválidas.",
        )
        return html_response(html, status="401 Unauthorized", set_cookie=_build_login_csrf_cookie(csrf_token))

    # Senha válida cria apenas uma sessão "MFA pendente" (sem permissões); o acesso
    # pleno só é liberado após a confirmação do segundo fator em /mfa.
    stage = legacy.auth_service.initial_session_stage(result.user)
    token, session = legacy.auth_service.create_session(user=result.user, auth_stage=stage, context_hash=g.context_hash)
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
    return redirect_response(next_path, set_cookie=session_cookie)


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
    return html_response(html)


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
        return html_response(html, status="400 Bad Request")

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
        return html_response(html, status="400 Bad Request")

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
        return html_response(html, status="400 Bad Request")

    # O admin recém-criado ainda não tem segundo fator: a sessão nasce "MFA pendente"
    # e o fluxo segue para o cadastro obrigatório do TOTP antes do acesso pleno.
    stage = legacy.auth_service.initial_session_stage(user)
    token, _ = legacy.auth_service.create_session(user=user, auth_stage=stage, context_hash=g.context_hash)
    legacy.audit_service.log_event(
        actor_user_id=user.id,
        action="user.bootstrap_admin",
        entity_type="user",
        entity_id=user.id,
        route="/setup",
        source=g.client_source,
    )
    session_cookie = ws.build_session_cookie(token, is_secure_request=g.is_secure_request)
    return redirect_response("/mfa/setup", set_cookie=session_cookie)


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
    target_id = web_support.int_or_none(raw_target) or 0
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
    return html_response(html)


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
    target_id = web_support.int_or_none(raw_target) or 0
    reason = form.get("reason", "").strip()

    _REAUTH_ALLOWED = {"csrf_token", "next", "scope", "password", "reason", "target_id", "code"}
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
        return html_response(html, status="400 Bad Request")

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
        return html_response(html, status="400 Bad Request")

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
        return html_response(html, status="429 Too Many Requests")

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
        return html_response(html, status="401 Unauthorized")

    if scope == "users:manage":
        _confirm_second_factor(auth_session, form.get("code", ""))
    token = legacy.auth_service.mark_session_reauthenticated(
        auth_session.session,
        scope=scope,
        reason=reason,
        target_id=target_id,
    )
    if not token:
        abort(403)
    legacy.audit_service.log_event(
        actor_user_id=auth_session.user.id,
        action="auth.reauthenticated",
        entity_type="session",
        entity_id=auth_session.session.id,
        route="/reauth",
        source=g.client_source,
        metadata={
            "scope": scope,
            "reason_hash": legacy.auth_service.hash_reason(reason),
            "reason_length": len(reason),
            "result": "granted",
        },
    )
    cookie = ws.build_session_cookie(token, is_secure_request=g.is_secure_request)
    return redirect_response(next_path, set_cookie=cookie)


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

    return _end_session("logged_out")


def _end_session(status: str) -> Response:
    cookie = ws.build_session_cookie("", is_secure_request=g.is_secure_request, delete=True)
    response = redirect_response("/login?status=" + status, set_cookie=cookie)
    response.headers["Clear-Site-Data"] = '"cache", "cookies", "storage"'
    return response


def _confirm_second_factor(auth, code: str) -> None:
    service = _legacy().auth_service
    if service.get_mfa_locked_until(auth.user.username, g.client_source):
        abort(429)
    if not service.verify_mfa_challenge(auth.user, code):
        service.register_failed_mfa(auth.user.username, g.client_source)
        _legacy()._audit(actor_user_id=auth.user.id, action="security.second_factor_denied", status="denied",
                         path=request.path, source=g.client_source)
        abort(403)
    service.clear_mfa_failures(auth.user.username)


@auth_bp.get("/account")
def account_get() -> Response:
    """Exibe a única sessão da conta e o formulário de troca da senha."""
    return html_response(render_template("auth/account.html", active_path="/account", auth_session=g.auth_session))


@auth_bp.post("/account/password")
def account_password() -> Response:
    """A conta vem da sessão, nunca do formulário."""
    auth = g.auth_session
    service = _legacy().auth_service
    form = request.form
    if set(form) != {"csrf_token", "current_password", "new_password", "code"}:
        abort(400)
    if not service.validate_csrf(auth.session, form["csrf_token"]):
        abort(403)
    result = service.authenticate_reauth(user=auth.user, password=form["current_password"], source=g.client_source)
    if result.status != "success":
        _legacy()._audit(actor_user_id=auth.user.id, action="auth.password_change", status="denied",
                         path=request.path, source=g.client_source)
        abort(429 if result.status == "locked" else 403)
    _confirm_second_factor(auth, form["code"])
    return _complete_password_change(auth, form["new_password"])


def _complete_password_change(auth, password: str) -> Response:
    try:
        _legacy().auth_service.change_password(auth, password)
    except PermissionError:
        abort(403)
    except ValueError as error:
        html = render_template("auth/account.html", active_path="/account", auth_session=auth, error_message=str(error))
        return html_response(html, status="400 Bad Request")
    _legacy()._audit(actor_user_id=auth.user.id, action="auth.password_change", path=request.path, source=g.client_source)
    return _end_session("password_changed")


@auth_bp.get("/recover")
def recover_get() -> Response:
    token = _generate_login_csrf()
    return html_response(render_template("auth/recover.html", csrf_token=token),
                         set_cookie=_build_login_csrf_cookie(token))


@auth_bp.post("/recover")
def recover_post() -> Response:
    form = request.form
    if set(form) != {"csrf_token", "username", "code", "backup_code", "new_password"}:
        abort(400)
    if not _validate_login_csrf(form["csrf_token"]):
        abort(403)
    service = _legacy().auth_service
    name = form["username"].strip().lower()
    if not name or len(name) > 64 or len(form["code"]) > 12 or len(form["backup_code"]) > 64:
        abort(400)
    if service.lockouts.locked_until("recover", name, g.client_source):
        abort(429)
    try:
        _complete_recovery(service, name, form)
    except ValueError:
        service.lockouts.register_failure("recover", name, g.client_source)
        _legacy()._audit(actor_user_id=None, action="account.recovery_failed", status="failure",
                         path=request.path, source=g.client_source)
        abort(400)
    return redirect_response("/login?status=password_changed")


def _complete_recovery(service, name, form) -> None:
    with business_transaction(service.database_path):
        service.recover_password(name, form["code"], form["backup_code"], form["new_password"])
        service.lockouts.clear_failures("recover", username=name)
        user = service.get_user_by_username(name)
        _legacy()._audit(actor_user_id=user.id if user else None, action="account.recovered",
                         path=request.path, source=g.client_source)
