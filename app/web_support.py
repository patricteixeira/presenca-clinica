"""Funções de apoio da camada web (sem mixins).

Reúne mascaramento, formatação de status, serialização e auxiliares de paginação
que antes viviam espalhados nos ``Web*Mixin``. São funções puras (ou que recebem os
services explicitamente), consumidas pelos blueprints Flask e pelos templates Jinja.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from app.config import DEFAULT_PAGE_SIZE
from app.formatting import format_date_pt_br, format_datetime_pt_br
from app.models import AttendanceRecord, PatientSummary
from app.services.auth_common import UNASSIGNED_UNIT_SENTINEL
from app.services.auth_service import (
    ROLE_ADMIN,
    ROLE_AUDITORIA,
    ROLE_OPTIONS,
    ROLE_RECEPCAO,
    AuthenticatedSession,
)

_ROLE_LABELS = {
    ROLE_ADMIN: "Administrador",
    ROLE_RECEPCAO: "Recepção",
    ROLE_AUDITORIA: "Auditoria",
}

_REAUTH_SCOPE_LABELS = {
    "audit:view": "a trilha de auditoria",
    "receipts:view": "os comprovantes e previews de registro",
    "users:manage": "a administração de usuários",
}

_STATUS_MESSAGES = {
    "saved": "Paciente salvo com sucesso.",
    "removed": "Paciente removido do fluxo operacional com histórico anonimizado.",
    "recorded": "Presença registrada com sucesso.",
    "logged_out": "Sessão encerrada com sucesso.",
    "session_refreshed": "Sessão encerrada. Entre novamente com as políticas atualizadas.",
    "user_saved": "Usuário criado com sucesso.",
    "user_updated": "Usuário atualizado com sucesso.",
    "pending_approval": "Aguardando outro administrador confirmar a mesma operação em até dez minutos.",
    "reset_requested": "O titular tem 15 minutos para recuperar a senha na tela de login.",
    "revoked": "Sessões encerradas.",
    "mfa_reset": "Segundo fator (MFA) zerado. O usuário fará novo cadastro no próximo login.",
}


def role_label(role: str) -> str:
    """Resolve o rótulo amigável do papel."""
    return _ROLE_LABELS.get(role, role.title())


def role_options() -> list[tuple[str, str]]:
    """Lista pares (valor, rótulo) dos papéis disponíveis, na ordem canônica."""
    return [(role, role_label(role)) for role in ROLE_OPTIONS]


def reauth_scope_label(scope: str) -> str:
    """Resolve o rótulo do escopo de reautenticação."""
    return _REAUTH_SCOPE_LABELS.get(scope, "o recurso sensível solicitado")


def unit_label(unit_id: int | None, units: list[Any]) -> str:
    """Retorna o nome da unidade ou '—' se não atribuída."""
    if unit_id is None:
        return "—"
    for unit in units:
        if unit.id == unit_id:
            return unit.name
    return f"#{unit_id}"


def viewer_unit_id(auth_session: AuthenticatedSession | None) -> int | None:
    """Unidade do espectador para isolamento por unidade (A-08).

    - Admin (ou ausência de sessão, já barrada antes pelo login): None = sem filtro.
    - Não-admin com unidade: filtra apenas pela própria unidade.
    - Não-admin SEM unidade: sentinel restritivo — vê apenas o pool sem unidade.
      Visão global é exclusiva do papel admin; herdá-la por falta de configuração
      era o bypass apontado nas recomendações de segurança de 2026-05-31.
    """
    if auth_session is None or auth_session.user.role == ROLE_ADMIN:
        return None
    if auth_session.user.unit_id is None:
        return UNASSIGNED_UNIT_SENTINEL
    return auth_session.user.unit_id


def mask_document(value: str) -> str:
    """Mascara documento antes da exibição."""
    normalized = "".join(character for character in value if character.isalnum())
    if not normalized:
        return "Não informado"
    if len(normalized) <= 4:
        return "*" * len(normalized)
    return "*" * (len(normalized) - 4) + normalized[-4:]


def mask_phone(value: str) -> str:
    """Mascara telefone antes da exibição."""
    normalized = "".join(character for character in value if character.isdigit())
    if not normalized:
        return "Não informado"
    if len(normalized) <= 4:
        return "*" * len(normalized)
    return "*" * (len(normalized) - 4) + normalized[-4:]


def status_message(status: str) -> str:
    """Resolve a mensagem de status (flash) a partir do código da query string."""
    return _STATUS_MESSAGES.get(status, "")


def lockout_message(retry_after_seconds: int, *, action_label: str = "login") -> str:
    """Monta a mensagem exibida quando o fluxo está temporariamente bloqueado."""
    if retry_after_seconds <= 0:
        return f"Muitas tentativas de {action_label}. Tente novamente mais tarde."
    minutes = max(1, (retry_after_seconds + 59) // 60)
    return (
        f"Muitas tentativas de {action_label}. "
        f"Tente novamente em aproximadamente {minutes} minuto(s)."
    )


def page_from_query(query: dict[str, list[str]]) -> int:
    """Extrai o número da página a partir da query string."""
    raw = (query.get("page") or ["1"])[0]
    page = int_or_none(raw)
    return page if page and page <= 1_000_000 else 1


def single_value(source: dict[str, list[str]], key: str) -> str:
    """Extrai um valor simples de uma estrutura de consulta multivalorada."""
    values = source.get(key, [])
    return values[0] if values else ""


def int_or_none(value: str) -> int | None:
    """Converte o valor informado para inteiro quando a entrada é válida."""
    if not value or len(value) > 10 or not value.isascii() or not value.isdecimal():
        return None
    number = int(value)
    return number if 0 < number <= 2_147_483_647 else None


def pagination_context(
    base_path: str,
    *,
    page: int,
    total_items: int,
    page_size: int = DEFAULT_PAGE_SIZE,
    query_params: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Calcula os dados de paginação consumidos pela macro Jinja (None quando cabe numa página)."""
    safe_page_size = max(1, page_size)
    if total_items <= safe_page_size:
        return None
    total_pages = max(1, (total_items + safe_page_size - 1) // safe_page_size)
    base_params = {
        key: value for key, value in (query_params or {}).items() if value.strip()
    }

    def page_href(target_page: int) -> str:
        params = dict(base_params)
        params["page"] = str(target_page)
        return f"{base_path}?{urlencode(params)}"

    return {
        "page": page,
        "total_pages": total_pages,
        "previous_href": page_href(page - 1) if page > 1 else "",
        "next_href": page_href(page + 1) if page < total_pages else "",
    }


def patient_to_dict(patient: PatientSummary) -> dict[str, Any]:
    """Serializa um paciente em dicionário para consumo web/JSON."""
    return {
        "id": patient.id,
        "full_name": patient.full_name,
        "document_id_masked": mask_document(patient.document_id),
        "medical_record_masked": mask_document(patient.medical_record),
        "has_biometrics": patient.has_biometrics,
        "has_photo": patient.has_photo,
        "birth_date": format_date_pt_br(patient.birth_date),
        "updated_at": format_datetime_pt_br(patient.updated_at),
        "procedures": [
            {"code": procedure.code, "name": procedure.name}
            for procedure in patient.procedures
        ],
    }


def record_to_dict(record: AttendanceRecord) -> dict[str, Any]:
    """Serializa um registro em dicionário para consumo web/JSON."""
    return {
        "id": record.id,
        "patient_id": record.patient_id,
        "check_in_at": format_datetime_pt_br(record.check_in_at),
        "biometric_mode": record.biometric_mode,
        "status": record.status,
    }


def sanitize_next_path(value: str) -> str:
    """Sanitiza o caminho de retorno aceitando apenas paths internos sem caracteres de controle."""
    from urllib.parse import urlsplit

    clean = (value or "").strip()
    if any(ord(character) < 32 or ord(character) == 127 for character in clean):
        return "/"
    if not clean.startswith("/") or clean.startswith("//") or "\\" in clean or len(clean) > 240:
        return "/"
    parts = urlsplit(clean)
    if parts.scheme or parts.netloc:
        return "/"
    return clean[:240]


def sanitize_scope(value: str) -> str:
    """Sanitiza o escopo de reautenticação informado."""
    clean = (value or "").strip()
    allowed = {"users:manage", "audit:view", "receipts:view", "patients:remove"}
    return clean if clean in allowed else ""


def is_valid_reason(value: str) -> bool:
    """Valida o motivo informado para reautenticação."""
    clean = value.strip()
    return 8 <= len(clean) <= 180


def selected_procedure_codes(value: str) -> list[str]:
    """Extrai códigos únicos (preservando ordem) da carga do formulário de procedimentos."""
    selected: list[str] = []
    seen: set[str] = set()
    for raw_code in value.split(","):
        code = raw_code.strip()
        if not code or code in seen:
            continue
        selected.append(code)
        seen.add(code)
    return selected


def resolve_patient_unit_kwargs(
    form: dict[str, str],
    auth_session: AuthenticatedSession | None,
    *,
    is_editing: bool,
) -> dict[str, Any]:
    """Monta os kwargs de unidade para create_patient / update_patient (A-08).

    - Admins reatribuem livremente via campo do formulário.
    - Não-admins que editam preservam a unidade gravada (preserve_unit=True).
    - Não-admins que criam herdam a própria unidade.
    """
    can_set_unit = auth_session is not None and auth_session.user.role == ROLE_ADMIN
    if is_editing:
        if can_set_unit:
            return {"unit_id": int_or_none(form.get("unit_id", "").strip())}
        return {"preserve_unit": True}
    if can_set_unit:
        return {"unit_id": int_or_none(form.get("unit_id", "").strip())}
    if auth_session is not None:
        return {"unit_id": auth_session.user.unit_id}
    return {}


def history_reference(*, period: str, week: str, month: str, year: str) -> str:
    """Deriva a referência textual do filtro de histórico a partir do período selecionado."""
    if period == "week":
        return week.strip()
    if period == "month":
        return month.strip()
    if period == "year":
        return year.strip()
    return ""
