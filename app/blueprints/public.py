"""Blueprint Flask das rotas públicas utilitárias: assets estáticos, /health e /favicon.ico."""

from __future__ import annotations

import json
from pathlib import Path

from flask import Blueprint, Response, current_app, make_response

from app.database import check_database_available
from app.services.biometric import probe_biometric_provider
from app.web_common import (
    APP_STYLES_ROUTE,
    BRAND_LOGO_PATH,
    BRAND_LOGO_ROUTE,
    CONFIRM_ACTION_SCRIPT_PATH,
    CONFIRM_ACTION_SCRIPT_ROUTE,
    FREQUENCY_SHEET_SCRIPT_PATH,
    FREQUENCY_SHEET_SCRIPT_ROUTE,
    FREQUENCY_SHEET_STYLES_PATH,
    FREQUENCY_SHEET_STYLES_ROUTE,
    PATIENT_PHOTO_SCRIPT_PATH,
    PATIENT_PHOTO_SCRIPT_ROUTE,
    PATIENT_PROCEDURES_SCRIPT_PATH,
    PATIENT_PROCEDURES_SCRIPT_ROUTE,
)
from app.web_render import error_response
from app.web_view_styles import WEB_APP_CSS

public_bp = Blueprint("public", __name__)

# Rotas servidas sem sessão autenticada (consumidas pela tela de login e pela ficha).
PUBLIC_ASSET_PATHS = frozenset(
    {
        BRAND_LOGO_ROUTE,
        APP_STYLES_ROUTE,
        CONFIRM_ACTION_SCRIPT_ROUTE,
        FREQUENCY_SHEET_STYLES_ROUTE,
        FREQUENCY_SHEET_SCRIPT_ROUTE,
        PATIENT_PHOTO_SCRIPT_ROUTE,
        PATIENT_PROCEDURES_SCRIPT_ROUTE,
        "/health",
        "/favicon.ico",
    }
)


def _file_response(file_path: Path, *, content_type: str) -> Response:
    """Serve o conteúdo de um arquivo de disco com Content-Type explícito."""
    if not file_path.exists() or not file_path.is_file():
        return error_response("Arquivo solicitado não encontrado.", status="404 Not Found")
    data = file_path.read_bytes()
    response = make_response(data, 200)
    response.headers["Content-Type"] = content_type
    response.headers["Content-Length"] = str(len(data))
    return response


def _text_response(body: str, *, content_type: str) -> Response:
    response = make_response(body, 200)
    response.headers["Content-Type"] = content_type
    return response


@public_bp.route(BRAND_LOGO_ROUTE, methods=["GET"])
def brand_logo() -> Response:
    return _file_response(BRAND_LOGO_PATH, content_type="image/svg+xml; charset=utf-8")


@public_bp.route(APP_STYLES_ROUTE, methods=["GET"])
def app_styles() -> Response:
    return _text_response(WEB_APP_CSS, content_type="text/css; charset=utf-8")


@public_bp.route(FREQUENCY_SHEET_STYLES_ROUTE, methods=["GET"])
def frequency_sheet_styles() -> Response:
    return _file_response(FREQUENCY_SHEET_STYLES_PATH, content_type="text/css; charset=utf-8")


@public_bp.route(FREQUENCY_SHEET_SCRIPT_ROUTE, methods=["GET"])
def frequency_sheet_script() -> Response:
    return _file_response(
        FREQUENCY_SHEET_SCRIPT_PATH, content_type="application/javascript; charset=utf-8"
    )


@public_bp.route(PATIENT_PHOTO_SCRIPT_ROUTE, methods=["GET"])
def patient_photo_script() -> Response:
    return _file_response(
        PATIENT_PHOTO_SCRIPT_PATH, content_type="application/javascript; charset=utf-8"
    )


@public_bp.route(PATIENT_PROCEDURES_SCRIPT_ROUTE, methods=["GET"])
def patient_procedures_script() -> Response:
    return _file_response(
        PATIENT_PROCEDURES_SCRIPT_PATH, content_type="application/javascript; charset=utf-8"
    )


@public_bp.route(CONFIRM_ACTION_SCRIPT_ROUTE, methods=["GET"])
def confirm_action_script() -> Response:
    """Confirmação de ações destrutivas via data-confirm (CSP não permite inline)."""
    return _file_response(
        CONFIRM_ACTION_SCRIPT_PATH, content_type="application/javascript; charset=utf-8"
    )


@public_bp.route("/health", methods=["GET"])
def health() -> Response:
    return _text_response(
        json.dumps({"status": "ok"}, ensure_ascii=False),
        content_type="application/json; charset=utf-8",
    )


@public_bp.route("/readyz", methods=["GET"])
def readiness() -> Response:
    """Readiness probe: 200 quando o banco responde, 503 caso contrário.

    Diferente de /health (liveness — só confirma que o processo subiu), aqui checamos
    a conectividade com o PostgreSQL. Um orquestrador deve parar de rotear tráfego
    quando este endpoint retorna 503.

    O estado do leitor biométrico é **reportado, mas não altera o código HTTP**. A
    decisão é deliberada: com o sensor fora, o sistema continua fazendo cadastro,
    consulta, folha de frequência e auditoria — tirar a aplicação inteira de rotação
    porque um dispositivo USB caiu seria pior que o problema. O campo
    ``checks.biometric_reader`` (``ok`` / ``indisponivel`` / ``nao-suportado``) existe
    para o monitoramento alertar a equipe técnica sem derrubar o atendimento.
    """
    legacy_app = current_app.config["LEGACY_APP"]
    database_ok = check_database_available(legacy_app.auth_service.database_path)
    biometric_state, biometric_detail = probe_biometric_provider(
        legacy_app.attendance_service.biometric_provider
    )
    payload = {
        "status": "ready" if database_ok else "unavailable",
        "checks": {"database": database_ok, "biometric_reader": biometric_state},
    }
    if biometric_detail:
        payload["biometric_reader_detail"] = biometric_detail
    response = make_response(
        json.dumps(payload, ensure_ascii=False), 200 if database_ok else 503
    )
    response.headers["Content-Type"] = "application/json; charset=utf-8"
    # Werkzeug normaliza o reason-phrase para MAIÚSCULAS; o contrato congela Title Case.
    response.status = "200 OK" if database_ok else "503 Service Unavailable"
    return response


@public_bp.route("/favicon.ico", methods=["GET"])
def favicon() -> Response:
    response = make_response("", 204)
    # Werkzeug normaliza o reason-phrase para MAIÚSCULAS; o contrato congela Title Case.
    response.status = "204 No Content"
    return response
