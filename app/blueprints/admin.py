"""Blueprint Flask das rotas administrativas e de auditoria: /users, /users/update, /audit.

Rotas privilegiadas protegidas por permissão (users:manage / audit:view) e
reautenticação por escopo (A-05). Renderização em templates Jinja puros; a lógica
de criação/atualização de usuários é tratada diretamente no blueprint.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlencode

from flask import Blueprint, Response, abort, current_app, g, render_template, request

from app import web_security as ws
from app import web_support
from app.blueprints.access import require_csrf_from_form, require_permission, require_recent_reauth_or_redirect
from app.config import APP_ENV, designated_approvers, DEFAULT_PAGE_SIZE
from app.database import business_transaction
from app.formatting import format_datetime_pt_br
from app.services.auth_service import ROLE_ADMIN, ROLE_RECEPCAO
from app.web_render import html_response, redirect_response

if TYPE_CHECKING:
    from app.web import PresencaClinicaWebApp

admin_bp = Blueprint("admin", __name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _legacy() -> "PresencaClinicaWebApp":
    return current_app.config["LEGACY_APP"]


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
    return html_response(html, status=status)


@admin_bp.route("/users", methods=["GET"])
def users_list() -> Response:
    """Página administrativa de usuários (RBAC)."""
    require_permission("users:manage")
    reauth_redirect = require_recent_reauth_or_redirect(next_path="/users", scope="users:manage")
    if reauth_redirect is not None:
        return reauth_redirect
    _legacy()._audit(actor_user_id=g.auth_session.user.id, action="users.viewed", entity_type="collection",
                     path=request.path, source=g.client_source)
    return _render_users(query=request.args.to_dict(flat=False))


@admin_bp.route("/users", methods=["POST"])
def users_create() -> Response:
    """Criação de usuário."""
    require_permission("users:manage")
    reauth_redirect = require_recent_reauth_or_redirect(next_path="/users", scope="users:manage")
    if reauth_redirect is not None:
        return reauth_redirect
    form = request.form.to_dict()
    require_csrf_from_form(form)
    legacy = _legacy()
    auth_session = g.auth_session
    try:
        ws.require_form_fields(
            form, {"csrf_token", "username", "password", "role", "is_active", "unit_id", "identity_checked"}
        )
        if APP_ENV == "production" and form.get("identity_checked") != "on":
            abort(400)
        _create_checked_user(legacy, auth_session, form)
    except ValueError as error:
        return _render_users(
            query={}, form_data=form, error_message=str(error), status="400 Bad Request"
        )
    return redirect_response("/users?" + urlencode({"status": "user_saved"}))


def _create_checked_user(legacy, auth_session, form) -> None:
    with business_transaction(legacy.auth_service.database_path):
        user = legacy.auth_service.create_user(
            username=form.get("username", ""),
            password=form.get("password", ""),
            role=form.get("role", ""),
            is_active=form.get("is_active") == "on",
            unit_id=web_support.int_or_none(form.get("unit_id", "").strip()),
        )
        legacy._audit(
            actor_user_id=auth_session.user.id if auth_session else None,
            action="user.created",
            entity_type="user",
            entity_id=user.id,
            path=request.path,
            source=g.client_source,
            metadata={"role": user.role, "is_active": user.is_active,
                      "identity_checked": form.get("identity_checked") == "on"},
        )


@admin_bp.route("/users/update", methods=["POST"])
def users_update() -> Response:
    """Atualização de usuário (papel, status, unidade)."""
    require_permission("users:manage")
    # next_path aponta para a página GET: voltar para esta rota POST-only após a
    # reautenticação renderizava o 405 cru do Werkzeug.
    reauth_redirect = require_recent_reauth_or_redirect(next_path="/users", scope="users:manage")
    if reauth_redirect is not None:
        return reauth_redirect
    form = request.form.to_dict()
    require_csrf_from_form(form)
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
    try:
        user = _apply_account_change(legacy, user_id, form)
    except ValueError as error:
        return _render_users(
            query={}, error_message=str(error), status="400 Bad Request"
        )
    if auth_session and auth_session.user.id == user.id:
        delete_cookie = ws.build_session_cookie(
            "", is_secure_request=g.is_secure_request, delete=True
        )
        return redirect_response("/login?status=session_refreshed", set_cookie=delete_cookie)
    return redirect_response("/users?" + urlencode({"status": "user_updated"}))


def _apply_account_change(legacy, user_id, form):
    # Não deixar uma falha da trilha atrasar uma revogação de emergência.
    if form.get("is_active") != "on":
        return _save_account(legacy, user_id, form)
    with business_transaction(legacy.auth_service.database_path):
        return _save_account(legacy, user_id, form)


def _save_account(legacy, user_id, form):
    auth_session = g.auth_session
    raw_unit_id = form.get("unit_id", "").strip()
    parsed_unit_id = web_support.int_or_none(raw_unit_id)
    clear_unit = raw_unit_id in ("", "0")
    user = legacy.auth_service.update_user(
        user_id,
        role=form.get("role", ""),
        is_active=form.get("is_active") == "on",
        new_password=form.get("new_password", ""),
        unit_id=parsed_unit_id if not clear_unit else None,
        clear_unit=clear_unit,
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
        },
    )
    return user


@admin_bp.route("/users/revoke-sessions", methods=["POST"])
def users_revoke_sessions() -> Response:
    """Revoga a conta indicada ou todas as sessões em uma emergência."""
    require_permission("users:manage")
    form = request.form.to_dict()
    require_csrf_from_form(form)
    if set(form) != {"csrf_token", "user_id"}:
        abort(400)
    redirect = require_recent_reauth_or_redirect(next_path="/users", scope="users:manage")
    if redirect is not None:
        return redirect
    legacy = _legacy()
    target = web_support.int_or_none(form["user_id"])
    if form["user_id"] == "all":
        legacy.auth_service.sessions.revoke_all_sessions()
    elif target and legacy.auth_service.get_user(target):
        legacy.auth_service.revoke_user_sessions(target)
    else:
        abort(400)
    legacy._audit(actor_user_id=g.auth_session.user.id, action="user.sessions_revoked", entity_type="user",
                  entity_id=target, path=request.path, source=g.client_source)
    return redirect_response("/login" if target in (None, g.auth_session.user.id) else "/users?status=revoked")


@admin_bp.post("/users/request-reset")
def request_reset() -> Response:
    require_permission("users:manage")
    form = request.form.to_dict()
    require_csrf_from_form(form)
    redirect = require_recent_reauth_or_redirect(next_path="/users", scope="users:manage")
    if redirect:
        return redirect
    if set(form) != {"csrf_token", "user_id", "identity_checked"} or form["identity_checked"] != "on":
        abort(400)
    target = web_support.int_or_none(form["user_id"])
    actor = g.auth_session.user.id
    with business_transaction(_legacy().auth_service.database_path):
        _request_reset(target, actor)
    return redirect_response("/users?status=reset_requested")


def _request_reset(target, actor) -> None:
    if not target or not _legacy().auth_service.controls.request_reset(target, actor):
        abort(403)
    _legacy()._audit(actor_user_id=actor, action="user.recovery_requested", entity_type="user",
                     metadata={"identity_checked": True},
                     entity_id=target, path=request.path, source=g.client_source)


@admin_bp.route("/users/reset-mfa", methods=["POST"])
def users_reset_mfa() -> Response:
    """Zera o segundo fator (MFA) de um usuário — recuperação administrativa.

    Usado quando o usuário perde o dispositivo TOTP e os códigos de backup. Não há
    autosserviço para isso (seria um bypass do próprio MFA): é ato de admin, com
    reauth e CSRF. O usuário fará novo cadastro de MFA no próximo login.
    """
    require_permission("users:manage")
    reauth_redirect = require_recent_reauth_or_redirect(next_path="/users", scope="users:manage")
    if reauth_redirect is not None:
        return reauth_redirect
    form = request.form.to_dict()
    require_csrf_from_form(form)
    legacy = _legacy()
    auth_session = g.auth_session
    user_id = web_support.int_or_none(form.get("user_id", "").strip())
    if user_id is None:
        return _render_users(
            query={},
            error_message="Identificador de usuário inválido.",
            status="400 Bad Request",
        )
    if set(form) != {"csrf_token", "user_id", "identity_checked"} or form.get("identity_checked") != "on":
        abort(400)
    if user_id == auth_session.user.id or not legacy.auth_service.get_user(user_id):
        abort(403)
    with business_transaction(legacy.auth_service.database_path):
        return _reset_with_audit(legacy, auth_session, user_id)


def _reset_with_audit(legacy, auth_session, user_id) -> Response:
    if APP_ENV == "production" and not legacy.auth_service.controls.approve(
        "mfa", user_id, auth_session.user.id, designated=designated_approvers()
    ):
        legacy._audit(actor_user_id=auth_session.user.id, action="user.mfa_pending", entity_type="user",
                      metadata={"identity_checked": True},
                      entity_id=user_id, path=request.path, source=g.client_source)
        return redirect_response("/users?status=pending_approval")
    did_reset = APP_ENV == "production" or legacy.auth_service.reset_user_mfa(user_id)
    legacy._audit(
        actor_user_id=auth_session.user.id if auth_session else None,
        action="user.mfa_reset",
        entity_type="user",
        entity_id=user_id,
        path=request.path,
        source=g.client_source,
        metadata={"reset_completed": did_reset, "identity_checked": True},
    )
    return redirect_response("/users?" + urlencode({"status": "mfa_reset"}))


# ---------------------------------------------------------------------------
# /audit
# ---------------------------------------------------------------------------


@admin_bp.route("/audit", methods=["GET"])
def audit_page() -> Response:
    """Trilha de auditoria (somente leitura)."""
    require_permission("audit:view")
    request_path = request.full_path.rstrip("?") if request.query_string else request.path
    reauth_redirect = require_recent_reauth_or_redirect(next_path=request_path, scope="audit:view")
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
    query = request.args.to_dict(flat=False)
    page = web_support.page_from_query(query)
    offset = (page - 1) * DEFAULT_PAGE_SIZE
    actor_id = None if auth_session.user.role == ROLE_ADMIN else auth_session.user.id
    total = legacy.audit_service.count_logs(actor_id=actor_id)
    chain_is_valid = legacy.audit_service.verify_chain()
    logs = legacy.audit_service.list_logs(limit=DEFAULT_PAGE_SIZE, offset=offset, actor_id=actor_id)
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
        chain_label="Íntegra" if chain_is_valid else "Alerta",
        pagination_ctx=web_support.pagination_context("/audit", page=page, total_items=total),
    )
    return html_response(html)
