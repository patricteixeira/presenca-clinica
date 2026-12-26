"""Verificações de acesso comuns à operação clínica e à administração."""

from urllib.parse import urlencode

from flask import Response, abort, current_app, g, request

from app import web_support
from app.web_render import redirect_response


def require_permission(permission: str) -> None:
    auth_session = g.get("auth_session")
    if auth_session is None:
        abort(403)
    legacy = current_app.config["LEGACY_APP"]
    allowed = legacy.auth_service.has_permission(auth_session.user, permission)
    g.setdefault("permissions", {})[permission] = allowed
    if not allowed:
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


def require_csrf_from_form(form: dict[str, str]) -> None:
    auth_session = g.get("auth_session")
    if auth_session is None:
        abort(403)
    legacy = current_app.config["LEGACY_APP"]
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


def require_recent_reauth_or_redirect(*, next_path: str, scope: str, target_id: int = 0) -> Response | None:
    """A-05: força reautenticação recente antes de prosseguir."""
    auth_session = g.get("auth_session")
    if auth_session is None:
        abort(403)
    legacy = current_app.config["LEGACY_APP"]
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
    return redirect_response("/reauth?" + urlencode(query))
