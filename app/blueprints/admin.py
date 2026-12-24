"""Blueprint Flask das rotas administrativas e de auditoria: /users, /users/update, /audit.

Rotas privilegiadas protegidas por permissão (users:manage / audit:view) e
reautenticação por escopo (A-05). Renderização em templates Jinja puros; a lógica
de criação/atualização de usuários é tratada diretamente no blueprint.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlencode

from flask import Blueprint, Response, abort, current_app, g, make_response, render_template, request

from app import web_security as ws
from app import web_support
from app.config import DEFAULT_PAGE_SIZE
from app.formatting import format_datetime_pt_br
from app.services.auth_service import ROLE_RECEPCAO

if TYPE_CHECKING:
    from app.web import PresencaClinicaWebApp

admin_bp = Blueprint("admin", __name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _legacy() -> "PresencaClinicaWebApp":
    return current_app.config["LEGACY_APP"]


def _query_dict() -> dict[str, list[str]]:
    return {key: request.args.getlist(key) for key in request.args}


def _read_form() -> dict[str, str]:
    return {key: request.form.get(key, "") for key in request.form}


def _html_response(html: str, *, status: str = "200 OK") -> Response:
    """Resposta HTML preservando o Title Case do status."""
    response = make_response(html, int(status.split(" ", 1)[0]))
    response.status = status
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    return response


def _redirect_response(location: str, *, set_cookie: str | None = None) -> Response:
    """Resposta 303 sanitizada contra header injection."""
    safe = location or "/"
    if any(ord(c) < 32 or ord(c) == 127 for c in safe):
        safe = "/"
    response = make_response("", 303)
    response.status = "303 See Other"
    response.headers["Location"] = safe
    if set_cookie:
        response.headers["Set-Cookie"] = set_cookie
    return response


def _require_permission(permission: str) -> None:
    auth_session = g.get("auth_session")
    if auth_session is None:
        abort(403)
    legacy = _legacy()
    if not legacy.auth_service.has_permission(auth_session.user, permission):
        legacy.audit_service.log_event(
            actor_user_id=auth_session.user.id,
            action="security.access_denied",
            entity_type="permission",
            status="denied",
            route=request.path,
            source=g.client_source,
            metadata={"permission": permission, "role": auth_session.user.role},
        )
        abort(403)


def _require_csrf_from_form(form: dict[str, str]) -> None:
    auth_session = g.get("auth_session")
    if auth_session is None:
        abort(403)
    legacy = _legacy()
    if not legacy.auth_service.validate_csrf(auth_session.session, form.get("csrf_token", "")):
        legacy.audit_service.log_event(
            actor_user_id=auth_session.user.id,
            action="security.csrf_invalid",
            entity_type="session",
            entity_id=auth_session.session.id,
            status="failure",
            route=request.path,
            source=g.client_source,
        )
        abort(403)


def _require_recent_reauth_or_redirect(*, next_path: str, scope: str, target_id: int = 0) -> Response | None:
    """A-05: força reautenticação recente antes de prosseguir."""
    auth_session = g.get("auth_session")
    if auth_session is None:
        abort(403)
    legacy = _legacy()
    if legacy.auth_service.is_session_reauthenticated(
        auth_session.session, scope=scope, target_id=target_id
    ):
        return None
    query: dict[str, str] = {
        "next": web_support.sanitize_next_path(next_path),
        "scope": scope,
    }
    if target_id:
        query["target_id"] = str(int(target_id))
    return _redirect_response("/reauth?" + urlencode(query))


# ---------------------------------------------------------------------------
# /users  e  /users/update
# ---------------------------------------------------------------------------


def _render_users(
    *,
    query: dict[str, list[str]],
    form_data: dict[str, str] | None = None,
    error_message: str = "",
    status: str = "200 OK",
) -> Response:
    """Renderiza a página administrativa de usuários via Jinja."""
    legacy = _legacy()
    auth_session = g.auth_session
    page = web_support.page_from_query(query)
    offset = (page - 1) * DEFAULT_PAGE_SIZE
    total = legacy.auth_service.count_users()
    users = legacy.auth_service.list_users(limit=DEFAULT_PAGE_SIZE, offset=offset)
    units = legacy.auth_service.list_units(active_only=True)
    form_values = {
        "username": "",
        "role": ROLE_RECEPCAO,
        "is_active": "on",
        "password": "",
        "unit_id": "",
    }
    if form_data is not None:
        form_values.update(form_data)
    user_rows = [
        {
            "id": user.id,
            "username": user.username,
            "role": user.role,
            "role_label": web_support.role_label(user.role),
            "is_active": user.is_active,
            "unit_id": user.unit_id,
            "unit_label": web_support.unit_label(user.unit_id, units),
            "updated_label": format_datetime_pt_br(user.updated_at or ""),
        }
        for user in users
    ]
    html = render_template(
        "users.html",
        active_path="/users",
        flash_message=web_support.status_message(web_support.single_value(query, "status")),
        error_message=error_message or web_support.single_value(query, "error"),
        csrf_token=auth_session.session.csrf_token if auth_session else "",
        form_values=form_values,
        role_choices=web_support.role_options(),
        units=units,
        users=user_rows,
        total=total,
        page=page,
        pagination_ctx=web_support.pagination_context("/users", page=page, total_items=total),
    )
    return _html_response(html, status=status)


@admin_bp.route("/users", methods=["GET"])
def users_list() -> Response:
    """Página administrativa de usuários (RBAC)."""
    _require_permission("users:manage")
    reauth_redirect = _require_recent_reauth_or_redirect(next_path="/users", scope="users:manage")
    if reauth_redirect is not None:
        return reauth_redirect
    return _render_users(query=_query_dict())


@admin_bp.route("/users", methods=["POST"])
def users_create() -> Response:
    """Criação de usuário."""
    _require_permission("users:manage")
    reauth_redirect = _require_recent_reauth_or_redirect(next_path="/users", scope="users:manage")
    if reauth_redirect is not None:
        return reauth_redirect
    form = _read_form()
    _require_csrf_from_form(form)
    legacy = _legacy()
    auth_session = g.auth_session
    try:
        ws.require_form_fields(
            form, {"csrf_token", "username", "password", "role", "is_active", "unit_id"}
        )
        user = legacy.auth_service.create_user(
            username=form.get("username", ""),
            password=form.get("password", ""),
            role=form.get("role", ""),
            is_active=form.get("is_active") == "on",
            unit_id=web_support.int_or_none(form.get("unit_id", "").strip()),
        )
    except ValueError as error:
        return _render_users(
            query={}, form_data=form, error_message=str(error), status="400 Bad Request"
        )
    legacy._audit(
        actor_user_id=auth_session.user.id if auth_session else None,
        action="user.created",
        entity_type="user",
        entity_id=user.id,
        path=request.path,
        source=g.client_source,
        metadata={"role": user.role, "is_active": user.is_active},
    )
    return _redirect_response("/users?" + urlencode({"status": "user_saved"}))


@admin_bp.route("/users/update", methods=["POST"])
def users_update() -> Response:
    """Atualização de usuário (papel, status, senha, unidade)."""
    _require_permission("users:manage")
    # next_path aponta para a página GET: voltar para esta rota POST-only após a
    # reautenticação renderizava o 405 cru do Werkzeug.
    reauth_redirect = _require_recent_reauth_or_redirect(next_path="/users", scope="users:manage")
    if reauth_redirect is not None:
        return reauth_redirect
    form = _read_form()
    _require_csrf_from_form(form)
    legacy = _legacy()
    auth_session = g.auth_session
    try:
        ws.require_form_fields(
            form, {"csrf_token", "user_id", "role", "is_active", "new_password", "unit_id"}
        )
    except ValueError as error:
        return _render_users(
            query={}, form_data=form, error_message=str(error), status="400 Bad Request"
        )
    user_id = web_support.int_or_none(form.get("user_id", "").strip())
    if user_id is None:
        return _render_users(
            query={},
            error_message="Identificador de usuário inválido.",
            status="400 Bad Request",
        )
    raw_unit_id = form.get("unit_id", "").strip()
    parsed_unit_id = web_support.int_or_none(raw_unit_id)
    clear_unit = raw_unit_id in ("", "0")
    try:
        user = legacy.auth_service.update_user(
            user_id,
            role=form.get("role", ""),
            is_active=form.get("is_active") == "on",
            new_password=form.get("new_password", ""),
            unit_id=parsed_unit_id if not clear_unit else None,
            clear_unit=clear_unit,
        )
    except ValueError as error:
        return _render_users(
            query={}, error_message=str(error), status="400 Bad Request"
        )
    legacy._audit(
        actor_user_id=auth_session.user.id if auth_session else None,
        action="user.updated",
        entity_type="user",
        entity_id=user.id,
        path=request.path,
        source=g.client_source,
        metadata={
            "role": user.role,
            "is_active": user.is_active,
            "password_rotated": bool(form.get("new_password", "").strip()),
        },
    )
    if auth_session and auth_session.user.id == user.id:
        delete_cookie = ws.build_session_cookie(
            "", is_secure_request=g.is_secure_request, delete=True
        )
        return _redirect_response("/login?status=session_refreshed", set_cookie=delete_cookie)
    return _redirect_response("/users?" + urlencode({"status": "user_updated"}))


@admin_bp.route("/users/reset-mfa", methods=["POST"])
def users_reset_mfa() -> Response:
    """Zera o segundo fator (MFA) de um usuário — recuperação administrativa.

    Usado quando o usuário perde o dispositivo TOTP e os códigos de backup. Não há
    autosserviço para isso (seria um bypass do próprio MFA): é ato de admin, com
    reauth e CSRF. O usuário fará novo cadastro de MFA no próximo login.
    """
    _require_permission("users:manage")
    reauth_redirect = _require_recent_reauth_or_redirect(next_path="/users", scope="users:manage")
    if reauth_redirect is not None:
        return reauth_redirect
    form = _read_form()
    _require_csrf_from_form(form)
    legacy = _legacy()
    auth_session = g.auth_session
    user_id = web_support.int_or_none(form.get("user_id", "").strip())
    if user_id is None:
        return _render_users(
            query={},
            error_message="Identificador de usuário inválido.",
            status="400 Bad Request",
        )
    did_reset = legacy.auth_service.reset_user_mfa(user_id)
    legacy._audit(
        actor_user_id=auth_session.user.id if auth_session else None,
        action="user.mfa_reset",
        entity_type="user",
        entity_id=user_id,
        path=request.path,
        source=g.client_source,
        metadata={"had_mfa": did_reset},
    )
    return _redirect_response("/users?" + urlencode({"status": "mfa_reset"}))


# ---------------------------------------------------------------------------
# /audit
# ---------------------------------------------------------------------------


@admin_bp.route("/audit", methods=["GET"])
def audit_page() -> Response:
    """Trilha de auditoria (somente leitura)."""
    _require_permission("audit:view")
    request_path = request.full_path.rstrip("?") if request.query_string else request.path
    reauth_redirect = _require_recent_reauth_or_redirect(next_path=request_path, scope="audit:view")
    if reauth_redirect is not None:
        return reauth_redirect
    legacy = _legacy()
    auth_session = g.auth_session
    legacy._audit(
        actor_user_id=auth_session.user.id if auth_session else None,
        action="audit.viewed",
        entity_type="audit_log",
        path=request.path,
        source=g.client_source,
        metadata={
            "scope": "audit:view",
            "reason_hash": auth_session.session.reauth_reason_hash if auth_session else "",
        },
    )
    query = _query_dict()
    page = web_support.page_from_query(query)
    offset = (page - 1) * DEFAULT_PAGE_SIZE
    total = legacy.audit_service.count_logs()
    chain_is_valid = legacy.audit_service.verify_chain()
    logs = legacy.audit_service.list_logs(limit=DEFAULT_PAGE_SIZE, offset=offset)
    log_rows = [
        {
            "when_label": format_datetime_pt_br(log.created_at),
            "actor_username": log.actor_username,
            "action": log.action,
            "entity_type": log.entity_type or "-",
            "entity_id": log.entity_id or "-",
            "status": log.status,
            "route": log.route or "-",
            "source_hash": log.source_hash or "-",
            "event_hash16": (log.event_hash or "-")[:16],
            "metadata_json": log.metadata_json,
        }
        for log in logs
    ]
    html = render_template(
        "audit.html",
        active_path="/audit",
        logs=log_rows,
        total=total,
        page=page,
        chain_label="Integra" if chain_is_valid else "Alerta",
        pagination_ctx=web_support.pagination_context("/audit", page=page, total_items=total),
    )
    return _html_response(html)
