"""Helpers de requisição, cookies e cabeçalhos de segurança (sem mixins).

Funções puras (ou que recebem o ``auth_service`` explicitamente) usadas pelos hooks
Flask (factory) e pelos blueprints. Portadas dos antigos ``WebRequestMixin``,
``WebResponseMixin`` e ``WebPublicDispatchMixin``.
"""

from __future__ import annotations

import hmac
import io
import secrets
from http import cookies
from ipaddress import ip_address, ip_network
from typing import Any
from urllib.parse import parse_qs

from app.config import (
    APP_FORCE_COOKIE_SECURE,
    APP_PUBLIC_BASE_URL,
    APP_PUBLIC_BASE_URL_HOST,
    APP_REQUIRE_HTTPS,
    APP_TRUSTED_PROXY_CIDRS,
    APP_TRUST_PROXY_HEADERS,
    MAX_FORM_BYTES,
    COOKIE_PREFIX,
    SESSION_COOKIE_NAME,
)

# Reexportado para um único alvo de patch nos testes (antes em web_request / web_dispatch_public).
__all__ = [
    "APP_PUBLIC_BASE_URL",
    "APP_PUBLIC_BASE_URL_HOST",
    "APP_REQUIRE_HTTPS",
    "APP_TRUST_PROXY_HEADERS",
    "APP_TRUSTED_PROXY_CIDRS",
]

LOGIN_CSRF_COOKIE_NAME = COOKIE_PREFIX + "presenca_clinica_login_csrf"
LOGIN_CSRF_MAX_AGE = 600


def read_cookies(environ: dict[str, Any]) -> dict[str, str]:
    """Lê os cookies da requisição."""
    header = environ.get("HTTP_COOKIE", "")
    if not header:
        return {}
    jar = cookies.SimpleCookie()
    jar.load(header)
    return {name: morsel.value for name, morsel in jar.items()}


def is_local_request(environ: dict[str, Any]) -> bool:
    """Informa se a requisição chegou diretamente da loopback, sem proxy intermediário."""
    proxy_headers = (
        "HTTP_X_FORWARDED_FOR",
        "HTTP_X_FORWARDED_PROTO",
        "HTTP_X_FORWARDED_HOST",
        "HTTP_X_REAL_IP",
        "HTTP_FORWARDED",
    )
    if any(environ.get(header) for header in proxy_headers):
        return False
    remote_addr = (environ.get("REMOTE_ADDR") or "").split("%", 1)[0].strip()
    if not remote_addr:
        return False
    try:
        return ip_address(remote_addr).is_loopback
    except ValueError:
        return False


def _is_loopback_host(environ: dict[str, Any]) -> bool:
    host = (environ.get("HTTP_HOST") or environ.get("SERVER_NAME") or "").strip()
    if host.startswith("["):
        host = host.removeprefix("[").split("]", 1)[0]
    else:
        host = host.split(":", 1)[0]
    clean_host = host.lower()
    if clean_host == "localhost":
        return True
    try:
        return ip_address(clean_host).is_loopback
    except ValueError:
        return False


def is_local_setup_request(environ: dict[str, Any]) -> bool:
    """Setup só é permitido em loopback real com Host de loopback."""
    return is_local_request(environ) and _is_loopback_host(environ)


def _trust_proxy_headers(environ: dict[str, Any]) -> bool:
    """Confia em headers de proxy só quando REMOTE_ADDR é proxy esperado."""
    if not APP_TRUST_PROXY_HEADERS:
        return False
    remote_addr = (environ.get("REMOTE_ADDR") or "").split("%", 1)[0].strip()
    if not remote_addr:
        return False
    try:
        source = ip_address(remote_addr)
    except ValueError:
        return False
    for cidr in APP_TRUSTED_PROXY_CIDRS:
        try:
            if source in ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    return False


def _normalize_client_source(value: str) -> str:
    """Normaliza IP de origem e limita valores inválidos recebidos do ambiente."""
    clean = (value or "").split("%", 1)[0].strip()
    if not clean:
        return ""
    try:
        return str(ip_address(clean))
    except ValueError:
        return clean[:120]


def client_source(environ: dict[str, Any]) -> str:
    """Obtém a origem do cliente, respeitando proxy confiável."""
    if _trust_proxy_headers(environ):
        forwarded_for = environ.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded_for:
            return _normalize_client_source(forwarded_for.split(",")[0])
    return _normalize_client_source(environ.get("REMOTE_ADDR") or "")


def is_secure_request(environ: dict[str, Any]) -> bool:
    """Informa se a requisição usa HTTPS."""
    if _trust_proxy_headers(environ):
        forwarded_proto = environ.get("HTTP_X_FORWARDED_PROTO", "")
        if forwarded_proto:
            return forwarded_proto.split(",")[0].strip().lower() == "https"
    return (environ.get("wsgi.url_scheme") or "").lower() == "https"


def to_https_url(environ: dict[str, Any]) -> str:
    """Monta a URL HTTPS equivalente, sem confiar no header Host (C-03)."""
    path = environ.get("PATH_INFO", "/") or "/"
    query = environ.get("QUERY_STRING", "")
    suffix = f"?{query}" if query else ""
    if APP_PUBLIC_BASE_URL:
        return f"{APP_PUBLIC_BASE_URL}{path}{suffix}"
    host = environ.get("HTTP_HOST")
    if not host:
        host = environ.get("SERVER_NAME", "localhost")
        port = environ.get("SERVER_PORT")
        if port and str(port) not in {"80", "443"}:
            host = f"{host}:{port}"
    return f"https://{host}{path}{suffix}"


def host_matches_public_base_url(environ: dict[str, Any]) -> bool:
    """Compara HTTP_HOST com APP_PUBLIC_BASE_URL_HOST normalizando porta padrão."""
    raw = (environ.get("HTTP_HOST") or "").strip().lower()
    if not raw:
        return False
    if APP_PUBLIC_BASE_URL.startswith("https://") and raw.endswith(":443"):
        raw = raw[:-4]
    elif APP_PUBLIC_BASE_URL.startswith("http://") and raw.endswith(":80"):
        raw = raw[:-3]
    return raw == APP_PUBLIC_BASE_URL_HOST


def _build_cookie(name: str, token: str, *, is_secure: bool, delete: bool, max_age: int | None) -> str:
    if len((name + token).encode("utf-8")) > 4096:
        raise ValueError("Cookie acima do limite.")
    jar = cookies.SimpleCookie()
    jar[name] = token or ""
    jar[name]["httponly"] = True
    jar[name]["path"] = "/"
    jar[name]["samesite"] = "Strict"
    if is_secure or APP_FORCE_COOKIE_SECURE:
        jar[name]["secure"] = True
    if delete:
        jar[name]["max-age"] = 0
        jar[name]["expires"] = "Thu, 01 Jan 1970 00:00:00 GMT"
    elif max_age is not None:
        jar[name]["max-age"] = max_age
    return jar.output(header="").strip()


def build_session_cookie(token: str, *, is_secure_request: bool, delete: bool = False) -> str:
    """Monta o cookie de sessão."""
    return _build_cookie(
        SESSION_COOKIE_NAME, token, is_secure=is_secure_request, delete=delete, max_age=None
    )


def build_login_csrf_cookie(token: str, *, is_secure_request: bool, delete: bool = False) -> str:
    """Monta o cookie do token CSRF anônimo emitido em GET /login (A-04)."""
    return _build_cookie(
        LOGIN_CSRF_COOKIE_NAME, token, is_secure=is_secure_request,
        delete=delete, max_age=LOGIN_CSRF_MAX_AGE,
    )


def read_login_csrf_cookie(environ: dict[str, Any]) -> str:
    """Lê o token CSRF anônimo armazenado no cookie."""
    return read_cookies(environ).get(LOGIN_CSRF_COOKIE_NAME, "").strip()


def generate_anonymous_csrf_token(auth_service: Any) -> str:
    """Gera um token CSRF anônimo (A-04) para formulários pré-login."""
    nonce = secrets.token_urlsafe(24)
    signature = auth_service.security.sign_value(f"login-csrf|{nonce}")
    return f"{nonce}.{signature}"


def validate_login_csrf(auth_service: Any, environ: dict[str, Any], form_token: str) -> bool:
    """Valida o par cookie+form do CSRF anônimo do /login (A-04)."""
    cookie_token = read_login_csrf_cookie(environ)
    clean_form = (form_token or "").strip()
    if not cookie_token or not clean_form:
        return False
    if not clean_form.isascii() or not cookie_token.isascii() or not hmac.compare_digest(cookie_token, clean_form):
        return False
    try:
        nonce, signature = cookie_token.rsplit(".", 1)
    except ValueError:
        return False
    expected = auth_service.security.sign_value(f"login-csrf|{nonce}")
    return hmac.compare_digest(signature, expected)


def security_headers(*, is_secure_request: bool, allow_camera: bool = False, nonce: str = "") -> list[tuple[str, str]]:
    """Monta os cabeçalhos de segurança padrão."""
    scripts = f"'nonce-{nonce}'" if nonce else "'none'"
    camera_policy = "camera=(self)" if allow_camera else "camera=()"
    headers = [
        ("Cache-Control", "no-store, max-age=0"),
        ("Pragma", "no-cache"),
        ("X-Frame-Options", "DENY"),
        ("Cross-Origin-Resource-Policy", "same-origin"),
        ("Cross-Origin-Opener-Policy", "same-origin"),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
        ("Permissions-Policy", f"geolocation=(), {camera_policy}, microphone=()"),
        (
            "Content-Security-Policy",
            "default-src 'self'; "
            "base-uri 'none'; "
            "connect-src 'self'; "
            "font-src 'self'; "
            "frame-ancestors 'none'; "
            "form-action 'self'; "
            "img-src 'self' data:; "
            "object-src 'none'; "
            f"script-src {scripts}; "
            "style-src 'self'; report-uri /csp-report",
        ),
    ]
    if is_secure_request:
        headers.append(("Strict-Transport-Security", "max-age=31536000; includeSubDomains"))
    return headers


def require_form_fields(form: dict[str, str], allowed_fields: set[str]) -> None:
    """Rejeita campos fora do contrato explícito do formulário."""
    unexpected = sorted(field for field in form if field not in allowed_fields)
    if unexpected:
        raise ValueError("O formulário contém campos não permitidos.")


def read_form(environ: dict[str, Any]) -> dict[str, str]:
    """Lê os dados do formulário com limite de tamanho e cache no environ."""
    cached = environ.get("codex.form_data")
    if isinstance(cached, dict):
        return cached
    try:
        content_length = int(environ.get("CONTENT_LENGTH", "0") or "0")
    except ValueError:
        content_length = 0
    if content_length < 0 or content_length > MAX_FORM_BYTES:
        raise ValueError("O corpo da requisição excede o limite permitido.")
    body = environ.get("wsgi.input", io.BytesIO()).read(content_length).decode("utf-8")
    parsed = parse_qs(body, keep_blank_values=True)
    form = {key: values[0] for key, values in parsed.items()}
    environ["codex.form_data"] = form
    return form
