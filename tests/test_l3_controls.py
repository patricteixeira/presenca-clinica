"""Contratos executáveis dos controles complementares do ASVS 5."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


def device_certificate():
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "terminal.test")])
    now = datetime.now(UTC)
    return (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=10)).not_valid_after(now + timedelta(hours=1))
            .sign(key, hashes.SHA256()))


class AdditionalControlTests(unittest.TestCase):
    def test_controls_waitress_production_requires_private_socket(self):
        from app import web
        with patch.object(web, "APP_ENV", "production"), patch.dict(os.environ, APP_GATEWAY_SOCKET=""), \
                patch("waitress.serve") as serve:
            self.assertRaisesRegex(RuntimeError, "APP_GATEWAY_SOCKET", web._serve_wsgi_app, None,
                                   host="127.0.0.1", port=8000)
        serve.assert_not_called()

    def test_controls_private_gateway_overwrites_untrusted_headers(self):
        from app.web import private_gateway
        from urllib.parse import quote
        app = private_gateway(lambda environ, _: environ)
        environ = dict(HTTP_X_PC_CLIENT_IP="192.0.2.12", HTTP_X_PC_CLIENT_VERIFY="SUCCESS",
                       HTTP_X_PC_CLIENT_CERT=quote("teste local"), HTTP_X_FORWARDED_FOR="192.0.2.23",
                       HTTP_X_FORWARDED_PROTO="http")
        forwarded = app(environ, None)
        self.assertEqual(forwarded["REMOTE_ADDR"], "192.0.2.12")
        self.assertEqual(forwarded["wsgi.url_scheme"], "https")
        self.assertNotIn("HTTP_X_FORWARDED_FOR", forwarded)
        self.assertEqual(forwarded["SSL_CLIENT_CERT"], "teste local")

    def test_controls_pool_capacity_in_production(self):
        from app import web
        with patch.object(web, "POOL_MAX_SIZE", 4, create=True):
            self.assertRaisesRegex(RuntimeError, "APP_DB_POOL_MAX_SIZE", web._validate_production)

    def test_controls_native_wsgi_validates_runtime(self):
        from app import web
        with patch("app.web.PresencaClinicaWebApp") as factory, patch("app.web.configure_logging"), \
                patch("app.web._validate_runtime_environment") as validate:
            result = web.create_wsgi_application()
            validate.assert_called_once()
            self.assertIs(result, factory.return_value)
            result.initialize_runtime.assert_called_once()
        with patch.object(web, "APP_ENV", "production"), patch.object(web, "APP_REQUIRE_HTTPS", False):
            self.assertRaisesRegex(RuntimeError, "APP_REQUIRE_HTTPS", web.create_wsgi_application)

    def test_controls_mtls_is_mandatory(self):
        from app.database import validate_production_dsn
        from scripts.postgres_transfer import connection_environment
        base = "postgresql://web@postgres.test/demo?sslmode=verify-full"
        self.assertRaises(RuntimeError, validate_production_dsn, base)
        self.assertRaises(ValueError, connection_environment, base, "production")
        url = base + "&sslcertmode=require&sslrootcert=/ca&sslcert=/cert&sslkey=/key&gssencmode=disable"
        validate_production_dsn(url)
        for option in ("sslcertmode=require", "sslrootcert=/ca", "sslcert=/cert", "sslkey=/key", "gssencmode=disable"):
            self.assertRaises(RuntimeError, validate_production_dsn, url.replace("&" + option, ""))
        self.assertRaises(RuntimeError, validate_production_dsn, url + "&ssl_min_protocol_version=TLSv1")
        env = connection_environment(url, "production")
        self.assertEqual(env["PGSSLCERT"], "/cert")
        self.assertEqual(env["PGSSLKEY"], "/key")
        self.assertEqual(env["PGSSLCERTMODE"], "require")

    def test_controls_device_identity_requires_verified_gateway(self):
        from app.services.terminal import certificate_id
        cert = device_certificate()
        pem = cert.public_bytes(serialization.Encoding.PEM).decode()
        fingerprint = cert.fingerprint(hashes.SHA256()).hex()
        self.assertEqual(certificate_id(dict(HTTP_SSL_CLIENT_VERIFY="SUCCESS", HTTP_SSL_CLIENT_CERT=pem)), "")
        self.assertEqual(certificate_id(dict(SSL_CLIENT_VERIFY="FAILED", SSL_CLIENT_CERT=pem)), "")
        self.assertEqual(certificate_id(dict(SSL_CLIENT_VERIFY="SUCCESS", SSL_CLIENT_CERT="inválido")), "")
        self.assertEqual(certificate_id(dict(SSL_CLIENT_VERIFY="SUCCESS", SSL_CLIENT_CERT=pem)), fingerprint)

    def test_controls_device_posture_is_live_and_bound(self):
        from app.services.terminal import compliant
        good = dict(checked_at=1000, user_id=9, managed=True, patched=True, encrypted=True)
        fingerprint = "b" * 64
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "policy.json"
            with patch.dict(os.environ, APP_DEVICE_POLICY_FILE=str(file)):
                self.assertFalse(compliant(fingerprint, 9, 1000))
                file.write_text(json.dumps({fingerprint: good}))
                self.assertTrue(compliant(fingerprint, 9, 1100))
                self.assertFalse(compliant(fingerprint, 9, 1301))
                self.assertFalse(compliant(fingerprint, 8, 1000))
                self.assertFalse(compliant(fingerprint, 9, 999))
                for prop in ("managed", "patched", "encrypted", "checked_at", "user_id"):
                    file.write_text(json.dumps({fingerprint: {**good, prop: "true"}}))
                    self.assertFalse(compliant(fingerprint, 9, 1000))
                file.write_text('{"k":1,"k":2}')
                self.assertFalse(compliant(fingerprint, 9, 1000))

    def test_controls_capacity_is_shared_and_released(self):
        from app.services.request_capacity import RequestCapacity
        limits = RequestCapacity()
        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(limits.reserve, ["origem-a"] * 12))
        self.assertEqual(sum(results), 2)
        self.assertTrue(limits.reserve("origem-b"))
        self.assertTrue(limits.reserve("origem-c"))
        self.assertFalse(limits.reserve("origem-d"))
        limits.release("origem-a")
        self.assertTrue(limits.reserve("origem-d"))

    def test_controls_clock_rejects_skew_and_nonfinite_values(self):
        from app.services.two_factor import trusted_instant
        for value in (float("nan"), float("inf"), 994.9, 1005.1, None):
            self.assertRaises(RuntimeError, trusted_instant, value, 1000)
        self.assertEqual(trusted_instant(1005.0, 1000), datetime.fromtimestamp(1005, UTC))
