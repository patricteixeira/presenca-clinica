"""Helpers de resposta Flask compartilhados pelos blueprints (sem mixins).

Centraliza a construção de Response HTML/redirect/erro forçando o status em Title
Case (Werkzeug normaliza o reason-phrase para MAIÚSCULAS, mas os testes congelam o
formato original do pipeline legado).
"""

from __future__ import annotations

from flask import Response, make_response, render_template


def html_response(
    html: str, *, status: str = "200 OK", allow_camera: bool = False, set_cookie: str | None = None,
) -> Response:
    """Resposta HTML preservando o Title Case do status."""
    response = make_response(html, int(status.split(" ", 1)[0]))
    response.status = status
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    if set_cookie:
        response.headers["Set-Cookie"] = set_cookie
    if allow_camera:
        response.headers["Permissions-Policy"] = "geolocation=(), camera=(self), microphone=()"
    return response


def redirect_response(location: str, *, set_cookie: str | None = None) -> Response:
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


def error_response(message: str, *, status: str) -> Response:
    """Renderiza a página de erro (sempre com o shell deslogado) com status Title Case."""
    html = render_template(
        "error.html",
        status=status,
        message=message,
        error_message=message,
        auth_session=None,
        active_path="",
    )
    return html_response(html, status=status)
