"""Testes unitários dos helpers de segurança web (`app.web_security`).

São funções puras (operam sobre o dicionário ``environ`` WSGI ou recebem o
``auth_service`` explicitamente), então não tocam banco e rodam rápido. O foco é
cobrir os ramos defensivos de proxy, HTTPS, cookies e CSRF anônimo que a suíte de
contrato exercitava só parcialmente (web_security era o módulo de menor cobertura).

Os parâmetros de proxy/HTTPS vêm de constantes de módulo (ver ``__all__``); os testes
as substituem com ``unittest.mock.patch`` no próprio ``app.web_security``.
"""

from __future__ import annotations

import io
import unittest
from unittest.mock import patch

from app import web_security as ws


class _FakeSecurity:
    """Stub de ``auth_service.security`` com assinatura HMAC determinística."""

    def sign_value(self, value: str) -> str:
        """Assina de forma fake mas estável (suficiente para o par cookie/form)."""
        return f"sig({value})"


class _FakeAuthService:
    def __init__(self) -> None:
        self.security = _FakeSecurity()


def _environ(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {"REMOTE_ADDR": "127.0.0.1"}
    base.update(overrides)
    return base


class ReadCookiesTests(unittest.TestCase):
    def test_empty_header_returns_empty_dict(self) -> None:
        """Sem cabeçalho Cookie, devolve dicionário vazio."""
        self.assertEqual(ws.read_cookies({}), {})

    def test_parses_multiple_cookies(self) -> None:
        """Extrai nome/valor de múltiplos cookies."""
        jar = ws.read_cookies({"HTTP_COOKIE": "a=1; b=dois"})
        self.assertEqual(jar["a"], "1")
        self.assertEqual(jar["b"], "dois")


class IsLocalRequestTests(unittest.TestCase):
    def test_loopback_without_proxy_headers_is_local(self) -> None:
        """Loopback puro, sem headers de proxy, é considerado local."""
        self.assertTrue(ws.is_local_request(_environ(REMOTE_ADDR="127.0.0.1")))

    def test_proxy_header_present_is_not_local(self) -> None:
        """Qualquer header de proxy presente derruba o status local."""
        env = _environ(REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="1.2.3.4")
        self.assertFalse(ws.is_local_request(env))

    def test_non_loopback_remote_is_not_local(self) -> None:
        """Origem não-loopback não é local."""
        self.assertFalse(ws.is_local_request(_environ(REMOTE_ADDR="10.0.0.5")))

    def test_invalid_remote_addr_is_not_local(self) -> None:
        """REMOTE_ADDR inválido não levanta e não é local."""
        self.assertFalse(ws.is_local_request(_environ(REMOTE_ADDR="nao-é-ip")))

    def test_empty_remote_addr_is_not_local(self) -> None:
        """REMOTE_ADDR vazio não é local."""
        self.assertFalse(ws.is_local_request({"REMOTE_ADDR": ""}))


class IsLocalSetupRequestTests(unittest.TestCase):
    def test_loopback_with_localhost_host_is_setup_local(self) -> None:
        """Loopback + Host localhost libera o setup."""
        env = _environ(REMOTE_ADDR="127.0.0.1", HTTP_HOST="localhost:8000")
        self.assertTrue(ws.is_local_setup_request(env))

    def test_ipv6_loopback_host_in_brackets(self) -> None:
        """Host IPv6 entre colchetes ([::1]) é reconhecido como loopback."""
        env = _environ(REMOTE_ADDR="::1", HTTP_HOST="[::1]:8000")
        self.assertTrue(ws.is_local_setup_request(env))

    def test_non_loopback_host_blocks_setup(self) -> None:
        """Host não-loopback (mesmo com REMOTE loopback) não libera setup."""
        env = _environ(REMOTE_ADDR="127.0.0.1", HTTP_HOST="presenca.example.test")
        self.assertFalse(ws.is_local_setup_request(env))


class TrustProxyHeadersTests(unittest.TestCase):
    def test_disabled_never_trusts(self) -> None:
        """Com a flag desligada, nunca confia em headers de proxy."""
        with patch.object(ws, "APP_TRUST_PROXY_HEADERS", False):
            self.assertFalse(ws._trust_proxy_headers(_environ(REMOTE_ADDR="10.0.0.1")))

    def test_enabled_but_remote_not_in_cidr(self) -> None:
        """Habilitado, mas REMOTE_ADDR fora dos CIDRs confiáveis → não confia."""
        with patch.object(ws, "APP_TRUST_PROXY_HEADERS", True), patch.object(
            ws, "APP_TRUSTED_PROXY_CIDRS", ("10.0.0.0/8",)
        ):
            self.assertFalse(ws._trust_proxy_headers(_environ(REMOTE_ADDR="192.168.1.1")))

    def test_enabled_and_remote_in_cidr(self) -> None:
        """Habilitado e REMOTE_ADDR dentro do CIDR confiável → confia."""
        with patch.object(ws, "APP_TRUST_PROXY_HEADERS", True), patch.object(
            ws, "APP_TRUSTED_PROXY_CIDRS", ("10.0.0.0/8",)
        ):
            self.assertTrue(ws._trust_proxy_headers(_environ(REMOTE_ADDR="10.1.2.3")))

    def test_invalid_remote_addr_does_not_trust(self) -> None:
        """REMOTE_ADDR inválido não confia (sem levantar)."""
        with patch.object(ws, "APP_TRUST_PROXY_HEADERS", True), patch.object(
            ws, "APP_TRUSTED_PROXY_CIDRS", ("10.0.0.0/8",)
        ):
            self.assertFalse(ws._trust_proxy_headers(_environ(REMOTE_ADDR="xpto")))

    def test_invalid_cidr_is_skipped(self) -> None:
        """CIDR malformado é ignorado, sem derrubar a checagem dos demais."""
        with patch.object(ws, "APP_TRUST_PROXY_HEADERS", True), patch.object(
            ws, "APP_TRUSTED_PROXY_CIDRS", ("nao-cidr", "10.0.0.0/8")
        ):
            self.assertTrue(ws._trust_proxy_headers(_environ(REMOTE_ADDR="10.9.9.9")))


class ClientSourceTests(unittest.TestCase):
    def test_trusted_proxy_uses_first_forwarded_for(self) -> None:
        """Atrás de proxy confiável, a origem vem do primeiro IP de X-Forwarded-For."""
        with patch.object(ws, "APP_TRUST_PROXY_HEADERS", True), patch.object(
            ws, "APP_TRUSTED_PROXY_CIDRS", ("10.0.0.0/8",)
        ):
            env = _environ(REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.7, 10.0.0.1")
            self.assertEqual(ws.client_source(env), "203.0.113.7")

    def test_untrusted_uses_remote_addr(self) -> None:
        """Sem proxy confiável, a origem é o REMOTE_ADDR (XFF é ignorado)."""
        with patch.object(ws, "APP_TRUST_PROXY_HEADERS", False):
            env = _environ(REMOTE_ADDR="198.51.100.2", HTTP_X_FORWARDED_FOR="1.1.1.1")
            self.assertEqual(ws.client_source(env), "198.51.100.2")


class IsSecureRequestTests(unittest.TestCase):
    def test_forwarded_proto_https_when_trusted(self) -> None:
        """Proxy confiável com X-Forwarded-Proto=https marca a requisição como segura."""
        with patch.object(ws, "APP_TRUST_PROXY_HEADERS", True), patch.object(
            ws, "APP_TRUSTED_PROXY_CIDRS", ("10.0.0.0/8",)
        ):
            env = _environ(REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_PROTO="https")
            self.assertTrue(ws.is_secure_request(env))

    def test_wsgi_url_scheme_https(self) -> None:
        """Sem proxy, usa wsgi.url_scheme."""
        self.assertTrue(ws.is_secure_request(_environ(**{"wsgi.url_scheme": "https"})))
        self.assertFalse(ws.is_secure_request(_environ(**{"wsgi.url_scheme": "http"})))


class ToHttpsUrlTests(unittest.TestCase):
    def test_uses_public_base_url_when_configured(self) -> None:
        """Com APP_PUBLIC_BASE_URL definida, monta a URL canônica (ignora Host do cliente)."""
        with patch.object(ws, "APP_PUBLIC_BASE_URL", "https://presenca.test"):
            env = {"PATH_INFO": "/login", "QUERY_STRING": "next=/x", "HTTP_HOST": "atacante"}
            self.assertEqual(ws.to_https_url(env), "https://presenca.test/login?next=/x")

    def test_falls_back_to_http_host(self) -> None:
        """Sem base URL, usa HTTP_HOST."""
        with patch.object(ws, "APP_PUBLIC_BASE_URL", ""):
            env = {"PATH_INFO": "/p", "QUERY_STRING": "", "HTTP_HOST": "host.local:8000"}
            self.assertEqual(ws.to_https_url(env), "https://host.local:8000/p")

    def test_falls_back_to_server_name_with_nonstandard_port(self) -> None:
        """Sem Host, monta a partir de SERVER_NAME e inclui porta não-padrão."""
        with patch.object(ws, "APP_PUBLIC_BASE_URL", ""):
            env = {"PATH_INFO": "/", "SERVER_NAME": "srv", "SERVER_PORT": "8443"}
            self.assertEqual(ws.to_https_url(env), "https://srv:8443/")


class HostMatchesPublicBaseUrlTests(unittest.TestCase):
    def test_strips_default_https_port(self) -> None:
        """:443 é normalizado ao comparar com o host canônico https."""
        with patch.object(ws, "APP_PUBLIC_BASE_URL", "https://presenca.test"), patch.object(
            ws, "APP_PUBLIC_BASE_URL_HOST", "presenca.test"
        ):
            self.assertTrue(ws.host_matches_public_base_url({"HTTP_HOST": "presenca.test:443"}))

    def test_strips_default_http_port(self) -> None:
        """:80 é normalizado ao comparar com host canônico http."""
        with patch.object(ws, "APP_PUBLIC_BASE_URL", "http://presenca.test"), patch.object(
            ws, "APP_PUBLIC_BASE_URL_HOST", "presenca.test"
        ):
            self.assertTrue(ws.host_matches_public_base_url({"HTTP_HOST": "presenca.test:80"}))

    def test_mismatch_returns_false(self) -> None:
        """Host diferente do canônico não casa."""
        with patch.object(ws, "APP_PUBLIC_BASE_URL", "https://presenca.test"), patch.object(
            ws, "APP_PUBLIC_BASE_URL_HOST", "presenca.test"
        ):
            self.assertFalse(ws.host_matches_public_base_url({"HTTP_HOST": "outro"}))

    def test_empty_host_returns_false(self) -> None:
        """Host vazio não casa."""
        self.assertFalse(ws.host_matches_public_base_url({}))


class CookieBuildingTests(unittest.TestCase):
    def test_session_cookie_secure_when_request_is_secure(self) -> None:
        """Cookie de sessão recebe Secure quando a requisição é HTTPS."""
        cookie = ws.build_session_cookie("tok", is_secure_request=True)
        self.assertIn("Secure", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)

    def test_session_cookie_not_secure_when_plain_and_not_forced(self) -> None:
        """Sem HTTPS e sem APP_FORCE_COOKIE_SECURE, não marca Secure."""
        with patch.object(ws, "APP_FORCE_COOKIE_SECURE", False):
            cookie = ws.build_session_cookie("tok", is_secure_request=False)
            self.assertNotIn("Secure", cookie)

    def test_force_cookie_secure_overrides_plain_request(self) -> None:
        """APP_FORCE_COOKIE_SECURE marca Secure mesmo sem HTTPS na requisição."""
        with patch.object(ws, "APP_FORCE_COOKIE_SECURE", True):
            cookie = ws.build_session_cookie("tok", is_secure_request=False)
            self.assertIn("Secure", cookie)

    def test_delete_cookie_sets_expiry(self) -> None:
        """Cookie marcado para deleção zera o max-age e expira no passado."""
        cookie = ws.build_session_cookie("", is_secure_request=True, delete=True)
        self.assertIn("Max-Age=0", cookie)
        self.assertIn("1970", cookie)

    def test_login_csrf_cookie_has_max_age(self) -> None:
        """Cookie do CSRF anônimo carrega o Max-Age configurado."""
        cookie = ws.build_login_csrf_cookie("tok", is_secure_request=True)
        self.assertIn(f"Max-Age={ws.LOGIN_CSRF_MAX_AGE}", cookie)


class LoginCsrfTests(unittest.TestCase):
    def setUp(self) -> None:
        self.auth = _FakeAuthService()

    def _valid_pair(self) -> str:
        token = ws.generate_anonymous_csrf_token(self.auth)
        return token

    def test_generate_and_validate_round_trip(self) -> None:
        """Token gerado é aceito quando cookie e form coincidem e a assinatura confere."""
        token = self._valid_pair()
        env = {"HTTP_COOKIE": f"{ws.LOGIN_CSRF_COOKIE_NAME}={token}"}
        self.assertTrue(ws.validate_login_csrf(self.auth, env, token))

    def test_missing_cookie_fails(self) -> None:
        """Sem cookie, falha."""
        token = self._valid_pair()
        self.assertFalse(ws.validate_login_csrf(self.auth, {}, token))

    def test_cookie_form_mismatch_fails(self) -> None:
        """Cookie e form diferentes falham."""
        token = self._valid_pair()
        env = {"HTTP_COOKIE": f"{ws.LOGIN_CSRF_COOKIE_NAME}={token}"}
        self.assertFalse(ws.validate_login_csrf(self.auth, env, token + "x"))

    def test_token_without_signature_separator_fails(self) -> None:
        """Token sem o separador nonce.assinatura falha no parse."""
        bad = "semponto"
        env = {"HTTP_COOKIE": f"{ws.LOGIN_CSRF_COOKIE_NAME}={bad}"}
        self.assertFalse(ws.validate_login_csrf(self.auth, env, bad))

    def test_tampered_signature_fails(self) -> None:
        """Assinatura adulterada (nonce válido, assinatura errada) falha."""
        forged = "nonce123.assinatura-errada"
        env = {"HTTP_COOKIE": f"{ws.LOGIN_CSRF_COOKIE_NAME}={forged}"}
        self.assertFalse(ws.validate_login_csrf(self.auth, env, forged))


class SecurityHeadersTests(unittest.TestCase):
    def test_hsts_only_on_secure_request(self) -> None:
        """HSTS aparece somente em requisição segura."""
        secure = dict(ws.security_headers(is_secure_request=True))
        plain = dict(ws.security_headers(is_secure_request=False))
        self.assertIn("Strict-Transport-Security", secure)
        self.assertNotIn("Strict-Transport-Security", plain)

    def test_camera_policy_toggle(self) -> None:
        """allow_camera alterna a Permissions-Policy de câmera."""
        with_cam = dict(ws.security_headers(is_secure_request=False, allow_camera=True))
        without = dict(ws.security_headers(is_secure_request=False, allow_camera=False))
        self.assertIn("camera=(self)", with_cam["Permissions-Policy"])
        self.assertIn("camera=()", without["Permissions-Policy"])

    def test_csp_has_no_unsafe_inline(self) -> None:
        """A CSP não pode conter 'unsafe-inline' (decisão de segurança do projeto)."""
        headers = dict(ws.security_headers(is_secure_request=True))
        self.assertNotIn("unsafe-inline", headers["Content-Security-Policy"])


class RequireFormFieldsTests(unittest.TestCase):
    def test_accepts_allowed_fields(self) -> None:
        """Campos dentro do contrato não levantam."""
        ws.require_form_fields({"a": "1", "b": "2"}, {"a", "b", "c"})

    def test_rejects_unexpected_field(self) -> None:
        """Campo fora do contrato levanta ValueError."""
        with self.assertRaisesRegex(ValueError, "não permitidos"):
            ws.require_form_fields({"a": "1", "x": "2"}, {"a"})


class ReadFormTests(unittest.TestCase):
    def _post_environ(self, body: str) -> dict[str, object]:
        raw = body.encode("utf-8")
        return {
            "CONTENT_LENGTH": str(len(raw)),
            "wsgi.input": io.BytesIO(raw),
        }

    def test_parses_form_and_caches(self) -> None:
        """Faz o parse do corpo e guarda em cache no environ."""
        env = self._post_environ("nome=João&papel=admin")
        form = ws.read_form(env)
        self.assertEqual(form["nome"], "João")
        self.assertEqual(form["papel"], "admin")
        self.assertIs(env["codex.form_data"], form)

    def test_returns_cached_value(self) -> None:
        """Se já há cache no environ, devolve sem reler o corpo."""
        sentinel = {"ja": "lido"}
        self.assertIs(ws.read_form({"codex.form_data": sentinel}), sentinel)

    def test_rejects_body_over_limit(self) -> None:
        """Corpo acima de MAX_FORM_BYTES é rejeitado antes do parse."""
        with patch.object(ws, "MAX_FORM_BYTES", 10):
            with self.assertRaisesRegex(ValueError, "limite"):
                ws.read_form(self._post_environ("x=" + "a" * 50))

    def test_invalid_content_length_treated_as_zero(self) -> None:
        """CONTENT_LENGTH inválido vira 0 (corpo vazio), sem levantar."""
        env = {"CONTENT_LENGTH": "abc", "wsgi.input": io.BytesIO(b"x=1")}
        self.assertEqual(ws.read_form(env), {})


if __name__ == "__main__":
    unittest.main()
