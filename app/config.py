from __future__ import annotations

import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit


def _get_bool(name: str, default: bool) -> bool:
    """Obtém um valor booleano."""
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _get_int(name: str, default: int) -> int:
    """Obtém um valor inteiro."""
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _get_csv(name: str, default: tuple[str, ...] = ()) -> tuple[str, ...]:
    """Obtém uma lista CSV."""
    value = os.getenv(name)
    if value is None:
        return default
    return tuple(item.strip() for item in value.split(",") if item.strip())


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
EXPORTS_DIR = BASE_DIR / "exports"
DATABASE_PATH = DATA_DIR / "presenca_clinica.db"
LOCAL_SECRET_KEY_PATH = DATA_DIR / "app_secret.key"
DATABASE_URL = os.getenv("PRESENCA_DATABASE_URL", "").strip()
TEST_DATABASE_URL = os.getenv("APP_TEST_DATABASE_URL", "").strip()

APP_TITLE = "Presença Clínica"
APP_TAGLINE = "Frequência de pacientes"
APP_ENV = os.getenv("APP_ENV", "development").strip().lower() or "development"

APP_HOST = os.getenv("APP_HOST", "127.0.0.1")
APP_PORT = _get_int("APP_PORT", 8000)


def _resolve_secret_key(
    configured_secret: str,
    *,
    app_env: str,
    secret_path: Path = LOCAL_SECRET_KEY_PATH,
) -> str:
    """Resolve a chave secreta."""
    clean_secret = configured_secret.strip()
    if clean_secret:
        return clean_secret
    if app_env == "production":
        return ""
    secret_path.parent.mkdir(parents=True, exist_ok=True)
    if secret_path.exists():
        persisted_secret = secret_path.read_text(encoding="utf-8").strip()
        if persisted_secret:
            return persisted_secret
    generated_secret = "dev-local-" + secrets.token_hex(24)
    secret_path.write_text(generated_secret + "\n", encoding="utf-8")
    return generated_secret


APP_SECRET_KEY = os.getenv("APP_SECRET_KEY", "")
DEV_FALLBACK_SECRET_KEY = _resolve_secret_key(APP_SECRET_KEY, app_env=APP_ENV)

APP_REQUIRE_HTTPS = _get_bool("APP_REQUIRE_HTTPS", APP_ENV == "production")
APP_TRUST_PROXY_HEADERS = _get_bool("APP_TRUST_PROXY_HEADERS", False)
APP_TRUSTED_PROXY_CIDRS = _get_csv("APP_TRUSTED_PROXY_CIDRS")
APP_ENABLE_ACCESS_LOGS = _get_bool("APP_ENABLE_ACCESS_LOGS", False)
# Kill switch para /setup: default ligado só fora de produção.
APP_SETUP_ENABLED = _get_bool("APP_SETUP_ENABLED", APP_ENV != "production")
# M-06: força o atributo Secure nos cookies mesmo quando o proxy não repassa
# X-Forwarded-Proto. Default casa com APP_REQUIRE_HTTPS — em produção HTTPS-only
# os cookies SEMPRE saem com Secure, eliminando o downgrade em rede interna.
APP_FORCE_COOKIE_SECURE = _get_bool("APP_FORCE_COOKIE_SECURE", APP_REQUIRE_HTTPS)


def _parse_public_base_url(raw: str) -> tuple[str, str]:
    """Valida APP_PUBLIC_BASE_URL e devolve (base_url_canônica, host_para_allowlist).

    Aceita string vazia (modo dev: sem allowlist, redirect HTTPS volta a usar HTTP_HOST).
    Quando preenchida, exige `https://host[:porta]` sem path/query/fragment.
    """
    clean = (raw or "").strip().rstrip("/")
    if not clean:
        return "", ""
    parts = urlsplit(clean)
    if parts.scheme not in {"http", "https"}:
        raise RuntimeError("APP_PUBLIC_BASE_URL deve começar com http:// ou https://.")
    if not parts.netloc:
        raise RuntimeError("APP_PUBLIC_BASE_URL precisa conter um host (ex.: https://presenca.example.test).")
    if parts.path or parts.query or parts.fragment:
        raise RuntimeError("APP_PUBLIC_BASE_URL não pode conter path, query ou fragment.")
    canonical = f"{parts.scheme}://{parts.netloc.lower()}"
    return canonical, parts.netloc.lower()


APP_PUBLIC_BASE_URL, APP_PUBLIC_BASE_URL_HOST = _parse_public_base_url(
    os.getenv("APP_PUBLIC_BASE_URL", "")
)

APP_TLS_CERTFILE = os.getenv("APP_TLS_CERTFILE", "").strip()
APP_TLS_KEYFILE = os.getenv("APP_TLS_KEYFILE", "").strip()
# Override consciente do guard de biometria simulada. Por padrão, APP_ENV=production
# recusa subir com MockBiometricProvider (ver biometric.ensure_biometric_provider_allowed).
# Demonstrações isoladas que aceitam o risco podem ligar esta flag. Em dev/test
# o guard nem é acionado, então a flag não tem efeito fora de produção.
APP_ALLOW_MOCK_BIOMETRICS = _get_bool("APP_ALLOW_MOCK_BIOMETRICS", False)
# Provider biométrico real, plugável por configuração (sem alterar código):
# formato "modulo:Classe" (ex.: "integracao.leitor:LeitorExemplo").
# A classe deve cumprir o Protocol BiometricProvider (enroll/verify/provider_name)
# e ter construtor sem argumentos. Vazio = MockBiometricProvider (demo).
APP_BIOMETRIC_PROVIDER = os.getenv("APP_BIOMETRIC_PROVIDER", "").strip()

# Criptografia em repouso é o default em TODAS as plataformas: no Windows via
# DPAPI, fora dele via envelope de software AES-256-GCM (backend "software").
# Desligar exige decisão explícita — e, em produção, também APP_ALLOW_PLAINTEXT_AT_REST
# (ver guard em data_protection.DataProtector).
APP_ENCRYPT_DATA_AT_REST = _get_bool("APP_ENCRYPT_DATA_AT_REST", True)
# Backend de cifra dos dados em repouso:
#   "auto"     — DPAPI quando disponível (Windows), senão envelope de software.
#   "dpapi"    — força DPAPI; recusa subir fora do Windows.
#   "software" — força o envelope AES-256-GCM derivado de APP_SECRET_KEY. Portável
#                entre máquinas (basta a mesma chave) — é o backend recomendado
#                para gerar backups portáveis.
APP_ENCRYPTION_BACKEND = os.getenv("APP_ENCRYPTION_BACKEND", "auto").strip().lower() or "auto"
# Override consciente do guard de plaintext em produção: só faz sentido quando a
# infraestrutura cifra por fora (TDE/volume cifrado) e o risco foi aceito formalmente.
APP_ALLOW_PLAINTEXT_AT_REST = _get_bool("APP_ALLOW_PLAINTEXT_AT_REST", False)
APP_DPAPI_SCOPE = os.getenv("APP_DPAPI_SCOPE", "user").strip().lower() or "user"
APP_DATA_PROTECTION_CONTEXT = (
    os.getenv("APP_DATA_PROTECTION_CONTEXT", "presenca-clinica.data.v1").strip()
    or "presenca-clinica.data.v1"
)
APP_DATA_PROTECTION_LEGACY_CONTEXTS = _get_csv("APP_DATA_PROTECTION_LEGACY_CONTEXTS")

SESSION_COOKIE_NAME = "presenca_clinica_session"
SESSION_IDLE_MINUTES = _get_int("SESSION_IDLE_MINUTES", 15)
SESSION_ABSOLUTE_MINUTES = _get_int("SESSION_ABSOLUTE_MINUTES", 4 * 60)
REAUTH_WINDOW_MINUTES = _get_int("REAUTH_WINDOW_MINUTES", 10)
SETUP_TOKEN_TTL_SECONDS = _get_int("SETUP_TOKEN_TTL_SECONDS", 300)

LOGIN_FAILURE_WINDOW_MINUTES = _get_int("LOGIN_FAILURE_WINDOW_MINUTES", 15)
LOGIN_FAILURE_LIMIT_USERNAME = _get_int("LOGIN_FAILURE_LIMIT_USERNAME", 5)
LOGIN_FAILURE_LIMIT_SOURCE = _get_int("LOGIN_FAILURE_LIMIT_SOURCE", 10)
LOGIN_LOCKOUT_MINUTES = _get_int("LOGIN_LOCKOUT_MINUTES", 15)

RATE_LIMIT_WINDOW_SECONDS = _get_int("RATE_LIMIT_WINDOW_SECONDS", 60)
RATE_LIMIT_SOURCE_REQUESTS = _get_int("RATE_LIMIT_SOURCE_REQUESTS", 120)
RATE_LIMIT_SESSION_REQUESTS = _get_int("RATE_LIMIT_SESSION_REQUESTS", 180)
RATE_LIMIT_WRITE_SOURCE_REQUESTS = _get_int("RATE_LIMIT_WRITE_SOURCE_REQUESTS", 30)
RATE_LIMIT_WRITE_SESSION_REQUESTS = _get_int("RATE_LIMIT_WRITE_SESSION_REQUESTS", 60)

MAX_FORM_BYTES = _get_int("MAX_FORM_BYTES", 220_000)
MAX_NAME_LENGTH = 120
MAX_DOCUMENT_LENGTH = 64
MAX_MEDICAL_RECORD_LENGTH = 64
MAX_PATIENT_PRINT_FIELD_LENGTH = 120
MAX_BIRTH_DATE_LENGTH = 20
MAX_PHONE_LENGTH = 32
MAX_NOTES_LENGTH = 2_000
MAX_BIOMETRIC_SAMPLE_LENGTH = 256
MAX_PATIENT_PHOTO_BYTES = 80_000

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100

BOOTSTRAP_ADMIN_USERNAME = os.getenv("APP_ADMIN_USERNAME", "").strip()
BOOTSTRAP_ADMIN_PASSWORD = os.getenv("APP_ADMIN_PASSWORD", "")
