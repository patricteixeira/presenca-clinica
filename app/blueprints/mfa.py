"""Blueprint Flask do segundo fator (TOTP): cadastro e verificação de login.

Estas rotas só fazem sentido para uma sessão em ``mfa_pending`` (senha já validada,
mas o segundo fator ainda não). O guarda em ``factory._mfa_guard`` garante que apenas
sessões neste estágio cheguem aqui; o estágio ativo é redirecionado para o painel.
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from flask import Blueprint, Response, abort, current_app, g, render_template, request
from itsdangerous import BadData, URLSafeTimedSerializer

from app.config import APP_TITLE
from app.services import two_factor
from app.services.auth_common import SESSION_STAGE_MFA_PENDING
from app.web_render import html_response as _html_response, redirect_response as _redirect_response
from app.web_security import build_session_cookie

if TYPE_CHECKING:
    from app.web import PresencaClinicaWebApp

mfa_bp = Blueprint("mfa", __name__)

# Campos aceitos nos formulários de MFA — qualquer extra vira 400 (mesmo contrato do login).
_SETUP_FIELDS = {"csrf_token", "proposal", "code"}
_VERIFY_FIELDS = {"csrf_token", "code"}


def _legacy() -> "PresencaClinicaWebApp":
    return current_app.config["LEGACY_APP"]


def _pending_session():
    """Garante que há uma sessão em ``mfa_pending``; aborta 403 caso contrário."""
    auth_session = g.get("auth_session")
    if auth_session is None or auth_session.session.auth_stage != SESSION_STAGE_MFA_PENDING:
        abort(403)
    return auth_session


def _proposal_serializer(auth_session) -> URLSafeTimedSerializer:
    """O QR e os códigos são visíveis ao titular, mas só o servidor pode propor o cadastro."""
    session = auth_session.session
    salt = f"mfa-enrollment:{session.id}:{session.csrf_token}"
    return URLSafeTimedSerializer(
        _legacy().auth_service.secret_key, salt=salt, signer_kwargs={"digest_method": hashlib.sha256}
    )


def _read_proposal(auth_session, proposal: str) -> tuple[str, list[str]]:
    if not proposal or len(proposal) > 1024:
        abort(400)
    try:
        secret, codes = _proposal_serializer(auth_session).loads(proposal, max_age=300)
    except (BadData, ValueError, TypeError):
        abort(400)
    return secret, codes


def _validate_csrf(auth_session, form_token: str) -> bool:
    """Valida o CSRF da sessão pendente."""
    return _legacy().auth_service.validate_csrf(auth_session.session, form_token)


# ---------------------------------------------------------------------------
# /mfa/setup — cadastro obrigatório do TOTP (primeiro login / usuário sem MFA)
# ---------------------------------------------------------------------------

@mfa_bp.route("/mfa/setup", methods=["GET"])
def mfa_setup_get() -> Response:
    """Exibe o QR do TOTP e os códigos de backup (mostrados uma única vez)."""
    auth_session = _pending_session()
    legacy = _legacy()
    if legacy.auth_service.is_mfa_enrolled(auth_session.user):
        return _redirect_response("/mfa")
    secret, backup_codes, qr_svg = legacy.auth_service.start_mfa_enrollment(auth_session.user)
    html = render_template(
        "auth/mfa_setup.html",
        csrf_token=auth_session.session.csrf_token,
        secret=secret,
        qr_svg=qr_svg,
        backup_codes=backup_codes,
        proposal=_proposal_serializer(auth_session).dumps([secret, backup_codes]),
        error_message="",
    )
    return _html_response(html)


@mfa_bp.route("/mfa/setup", methods=["POST"])
def mfa_setup_post() -> Response:
    """Confirma o cadastro exigindo um TOTP válido para o segredo proposto."""
    auth_session = _pending_session()
    legacy = _legacy()
    form = request.form

    if not _validate_csrf(auth_session, form.get("csrf_token", "")):
        abort(403)
    if legacy.auth_service.is_mfa_enrolled(auth_session.user):
        abort(403)
    if set(form) != _SETUP_FIELDS:
        abort(400)
    if legacy.auth_service.get_mfa_locked_until(auth_session.user.username, g.client_source):
        return _render_verify_locked(auth_session)
    proposal = form["proposal"]
    secret, backup_codes = _read_proposal(auth_session, proposal)
    state = legacy.auth_service.complete_mfa_enrollment(
        auth_session.user,
        secret=secret,
        code=form.get("code", ""),
        backup_codes=backup_codes,
    )
    if state is None:
        legacy.auth_service.register_failed_mfa(auth_session.user.username, g.client_source)
        return _render_setup_error(auth_session, secret, backup_codes, proposal)
    legacy.auth_service.clear_mfa_failures(username=auth_session.user.username)
    return _promote_and_redirect(auth_session, action="auth.mfa_enrolled")


def _render_setup_error(auth_session, secret: str, backup_codes: list[str], proposal: str) -> Response:
    """Reapresenta o formulário de cadastro preservando segredo e códigos."""
    legacy = _legacy()
    qr_svg = ""
    if secret:
        uri = two_factor.provisioning_uri(
            secret, account_name=auth_session.user.username, issuer=APP_TITLE
        )
        qr_svg = two_factor.qr_svg(uri)
    legacy.audit_service.log_event(
        actor_user_id=auth_session.user.id,
        action="auth.mfa_enrolled",
        entity_type="session",
        entity_id=auth_session.session.id,
        status="failure",
        route="/mfa/setup",
        source=g.client_source,
        metadata={"reason_code": "invalid_totp"},
    )
    html = render_template(
        "auth/mfa_setup.html",
        csrf_token=auth_session.session.csrf_token,
        secret=secret,
        qr_svg=qr_svg,
        backup_codes=backup_codes,
        proposal=proposal,
        error_message="Código inválido. Confira o app autenticador e tente novamente.",
    )
    return _html_response(html, status="400 Bad Request")


# ---------------------------------------------------------------------------
# /mfa — verificação do segundo fator no login (usuário já cadastrado)
# ---------------------------------------------------------------------------

@mfa_bp.route("/mfa", methods=["GET"])
def mfa_verify_get() -> Response:
    """Solicita o código TOTP (ou um código de backup) para promover a sessão."""
    auth_session = _pending_session()
    if not _legacy().auth_service.is_mfa_enrolled(auth_session.user):
        return _redirect_response("/mfa/setup")
    html = render_template(
        "auth/mfa_verify.html",
        csrf_token=auth_session.session.csrf_token,
        error_message="",
    )
    return _html_response(html)


@mfa_bp.route("/mfa", methods=["POST"])
def mfa_verify_post() -> Response:
    """Valida o segundo fator; em sucesso promove a sessão para ``active``."""
    auth_session = _pending_session()
    legacy = _legacy()
    form = request.form

    if not _validate_csrf(auth_session, form.get("csrf_token", "")):
        abort(403)
    if sorted(f for f in form if f not in _VERIFY_FIELDS):
        abort(400)
    if not legacy.auth_service.is_mfa_enrolled(auth_session.user):
        return _redirect_response("/mfa/setup")

    username = auth_session.user.username
    locked_until = legacy.auth_service.get_mfa_locked_until(username, g.client_source)
    if locked_until:
        return _render_verify_locked(auth_session)
    if not legacy.auth_service.verify_mfa_challenge(auth_session.user, form.get("code", "")):
        return _render_verify_error(auth_session)
    legacy.auth_service.clear_mfa_failures(username=username)
    return _promote_and_redirect(auth_session, action="auth.mfa_verified")


def _render_verify_error(auth_session) -> Response:
    """Registra a falha de segundo fator (com lockout) e reapresenta o formulário."""
    legacy = _legacy()
    legacy.auth_service.register_failed_mfa(auth_session.user.username, g.client_source)
    legacy.audit_service.log_event(
        actor_user_id=auth_session.user.id,
        action="auth.mfa_verified",
        entity_type="session",
        entity_id=auth_session.session.id,
        status="failure",
        route=request.path,
        source=g.client_source,
        metadata={"reason_code": "invalid_totp"},
    )
    html = render_template(
        "auth/mfa_verify.html",
        csrf_token=auth_session.session.csrf_token,
        error_message="Código de verificação inválido.",
    )
    return _html_response(html, status="401 Unauthorized")


def _render_verify_locked(auth_session) -> Response:
    """Resposta 429 quando o segundo fator está temporariamente bloqueado."""
    _legacy().audit_service.log_event(
        actor_user_id=auth_session.user.id,
        action="security.mfa_throttled",
        entity_type="session",
        entity_id=auth_session.session.id,
        status="denied",
        route=request.path,
        source=g.client_source,
        metadata={"reason_code": "lockout"},
    )
    html = render_template(
        "auth/mfa_verify.html",
        csrf_token=auth_session.session.csrf_token,
        error_message="Muitas tentativas. Aguarde alguns minutos e tente novamente.",
    )
    return _html_response(html, status="429 Too Many Requests")


def _promote_and_redirect(auth_session, *, action: str) -> Response:
    """Promove a sessão para ``active`` e segue para o painel."""
    legacy = _legacy()
    token = legacy.auth_service.promote_session(auth_session.session.id)
    if not token:
        abort(403)
    legacy.audit_service.log_event(
        actor_user_id=auth_session.user.id,
        action=action,
        entity_type="session",
        entity_id=auth_session.session.id,
        route=request.path,
        source=g.client_source,
    )
    cookie = build_session_cookie(token, is_secure_request=g.is_secure_request)
    return _redirect_response("/", set_cookie=cookie)
