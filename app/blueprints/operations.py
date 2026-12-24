"""Blueprint Flask das rotas operacionais: dashboard, pacientes, presença, registros, comprovantes e APIs.

Renderização em templates Jinja puros; a lógica operacional (cadastro/edição de
paciente, remoção, presença) é tratada diretamente no blueprint, usando os services
do app e os helpers concretos em ``web_support`` / ``web_security``.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from flask import Blueprint, Response, abort, current_app, g, make_response, render_template, request

from app import web_security as ws
from app import web_support
from app.config import DEFAULT_PAGE_SIZE
from app.formatting import format_date_pt_br, format_datetime_pt_br
from app.services.attendance_receipts import ReceiptNotFoundError
from app.services.auth_common import ROLE_ADMIN, can_access_patient
from app.services.frequency_sheet_service import FrequencySheetService
from app.web_common import FREQUENCY_SHEET_SCRIPT_ROUTE, FREQUENCY_SHEET_STYLES_ROUTE
from app.web_render import error_response

if TYPE_CHECKING:
    from app.web import PresencaClinicaWebApp

operations_bp = Blueprint("operations", __name__)

PATIENTS_PAGE_SIZE = 10


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _legacy() -> "PresencaClinicaWebApp":
    return current_app.config["LEGACY_APP"]


def _query_dict() -> dict[str, list[str]]:
    """Converte ``request.args`` para o formato que os renderizadores legados esperam."""
    return {key: request.args.getlist(key) for key in request.args}


def _html_response(html: str, *, status: str = "200 OK", allow_camera: bool = False) -> Response:
    """Constrói uma resposta HTML preservando o Title Case do status (Werkzeug força MAIÚSCULAS)."""
    response = make_response(html, int(status.split(" ", 1)[0]))
    response.status = status
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    if allow_camera:
        # ``setdefault`` no after_request preserva esta política específica de câmera.
        response.headers["Permissions-Policy"] = "geolocation=(), camera=(self), microphone=()"
    return response


def _redirect_response(location: str) -> Response:
    """Resposta 303 sanitizada contra header injection."""
    safe = location or "/"
    if any(ord(c) < 32 or ord(c) == 127 for c in safe):
        safe = "/"
    response = make_response("", 303)
    response.status = "303 See Other"
    response.headers["Location"] = safe
    return response


def _require_permission(permission: str) -> None:
    """Replica ``_ensure_permission`` legado — `g.auth_session` deve existir."""
    auth_session = g.get("auth_session")
    if auth_session is None:
        # before_request já trata anônimos; rotas que chegam aqui sem sessão são bug.
        abort(403)
    legacy = _legacy()
    if not legacy.auth_service.has_permission(auth_session.user, permission):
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


def _require_csrf_from_form(form: dict[str, str]) -> None:
    """Valida o CSRF token do formulário contra a sessão ativa."""
    auth_session = g.get("auth_session")
    if auth_session is None:
        abort(403)
    legacy = _legacy()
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


def _read_form() -> dict[str, str]:
    """Lê o formulário no mesmo formato que os handlers legados esperam (dict[str,str])."""
    return {key: request.form.get(key, "") for key in request.form}


def _int_or_none(value: str) -> int | None:
    return int(value) if value and value.isdigit() else None


def _require_recent_reauth_or_redirect(
    *, next_path: str, scope: str, target_id: int = 0
) -> Response | None:
    """A-05: força reautenticação recente antes de prosseguir."""
    auth_session = g.get("auth_session")
    if auth_session is None:
        abort(403)
    legacy = _legacy()
    if legacy.auth_service.is_session_reauthenticated(
        auth_session.session,
        scope=scope,
        target_id=target_id,
    ):
        return None
    query: dict[str, str] = {
        "next": web_support.sanitize_next_path(next_path),
        "scope": scope,
    }
    if target_id:
        query["target_id"] = str(int(target_id))
    return _redirect_response("/reauth?" + urlencode(query))


def _json_response(payload: dict[str, Any], *, status: str = "200 OK") -> Response:
    """Resposta JSON padronizada."""
    response = make_response(
        json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        int(status.split(" ", 1)[0]),
    )
    response.status = status
    response.headers["Content-Type"] = "application/json; charset=utf-8"
    return response


# ---------------------------------------------------------------------------
# /  (dashboard)
# ---------------------------------------------------------------------------


@operations_bp.route("/", methods=["GET"])
def dashboard() -> Response:
    """Painel inicial pós-login."""
    _require_permission("dashboard:view")
    legacy = _legacy()
    viewer_unit_id = web_support.viewer_unit_id(g.auth_session)
    recent = legacy.attendance_service.list_records(limit=5, offset=0, viewer_unit_id=viewer_unit_id)
    recent_records = [
        {
            "id": record.id,
            "patient_name": record.patient_name,
            "check_in_at_label": format_datetime_pt_br(record.check_in_at),
            "status": record.status,
        }
        for record in recent
    ]
    html = render_template(
        "dashboard.html",
        active_path="/",
        total_patients=legacy.patient_service.count_patients(viewer_unit_id=viewer_unit_id),
        total_records=legacy.attendance_service.count_records(viewer_unit_id=viewer_unit_id),
        active_biometrics=legacy.patient_service.count_patients_with_biometrics(viewer_unit_id=viewer_unit_id),
        recent_records=recent_records,
    )
    return _html_response(html)


# ---------------------------------------------------------------------------
# /patients
# ---------------------------------------------------------------------------


def _can_edit_patients() -> bool:
    auth_session = g.auth_session
    return bool(
        auth_session and _legacy().auth_service.has_permission(auth_session.user, "patients:edit")
    )


def _render_patients_list(*, search_term: str = "", query: dict[str, list[str]]) -> Response:
    """Renderiza a listagem de pacientes (GET e POST de busca)."""
    legacy = _legacy()
    auth_session = g.auth_session
    search = (search_term or web_support.single_value(query, "q")).strip()
    page = web_support.page_from_query(query)
    offset = (page - 1) * PATIENTS_PAGE_SIZE
    viewer_unit_id = web_support.viewer_unit_id(auth_session)
    patients, total = legacy.patient_service.page_patients(
        search=search, limit=PATIENTS_PAGE_SIZE, offset=offset, viewer_unit_id=viewer_unit_id
    )
    rows = [
        {
            "id": patient.id,
            "full_name": patient.full_name,
            "birth_label": format_date_pt_br(patient.birth_date),
            "document_masked": web_support.mask_document(patient.document_id),
            "medical_masked": web_support.mask_document(patient.medical_record),
            "phone_masked": web_support.mask_phone(patient.phone),
            "procedures": patient.procedures,
            "has_photo": patient.has_photo,
            "has_biometrics": patient.has_biometrics,
        }
        for patient in patients
    ]
    html = render_template(
        "patients/list.html",
        active_path="/patients",
        flash_message=web_support.status_message(web_support.single_value(query, "status")),
        error_message=web_support.single_value(query, "error"),
        csrf_token=auth_session.session.csrf_token if auth_session else "",
        search=search,
        patients=rows,
        total=total,
        page=page,
        pagination_ctx=web_support.pagination_context(
            "/patients", page=page, total_items=total, page_size=PATIENTS_PAGE_SIZE,
            query_params={"q": search},
        ),
    )
    return _html_response(html)


def _patient_form_values(selected: Any) -> dict[str, str]:
    """Monta os valores iniciais do formulário a partir do paciente selecionado (ou em branco)."""
    if selected is None:
        # Cadastro novo: todos os campos textuais vazios.
        empty_fields = (
            "full_name", "document_id", "medical_record", "attendance", "city",
            "district", "state", "doctor", "bed", "appointment_datetime",
            "same_registration", "cns", "sex", "marital_status", "apac_number",
            "apac_validity", "phone", "notes",
        )
        values = {field: "" for field in empty_fields}
        values.update({
            "patient_id": "", "birth_date": "", "biometric_sample": "",
            "photo_data": "", "procedure_codes": "", "unit_id": "",
        })
        return values
    selected_id = selected.id if selected.id is not None else 0
    return {
        "patient_id": str(selected_id) if selected_id else "",
        "full_name": selected.full_name,
        "document_id": selected.document_id,
        "medical_record": selected.medical_record,
        "attendance": selected.attendance,
        "city": selected.city,
        "district": selected.district,
        "state": selected.state,
        "doctor": selected.doctor,
        "bed": selected.bed,
        "appointment_datetime": selected.appointment_datetime,
        "same_registration": selected.same_registration,
        "cns": selected.cns,
        "sex": selected.sex,
        "marital_status": selected.marital_status,
        "apac_number": selected.apac_number,
        "apac_validity": selected.apac_validity,
        "birth_date": format_date_pt_br(selected.birth_date),
        "phone": selected.phone,
        "notes": selected.notes,
        "biometric_sample": "",
        "photo_data": "",
        "procedure_codes": ",".join(p.code for p in selected.procedures),
        "unit_id": str(selected.unit_id) if selected.unit_id is not None else "",
    }


def _patient_photo_context(form_values: dict[str, str], selected: Any) -> dict[str, str]:
    """Resolve a foto exibida e o valor do input oculto, aceitando apenas JPEG base64."""
    patient_photo = form_values["photo_data"] or (selected.photo_data if selected else "")
    safe_patient_photo = patient_photo if patient_photo.startswith("data:image/jpeg;base64,") else ""
    photo_input_value = form_values["photo_data"] if form_values["photo_data"] == safe_patient_photo else ""
    return {"safe_patient_photo": safe_patient_photo, "photo_input_value": photo_input_value}


def _patient_procedure_context(codes_value: str) -> dict[str, Any]:
    """Monta as opções do catálogo e a lista de procedimentos selecionados."""
    selected_codes = web_support.selected_procedure_codes(codes_value)
    selected_set = set(selected_codes)
    catalog = _legacy().patient_service.list_radiotherapy_procedures()
    by_code = {p.code: p for p in catalog}
    procedure_options = [
        {"code": p.code, "name": p.name, "selected": p.code in selected_set,
         "search_text": f"{p.code} {p.name}"}
        for p in catalog
    ]
    selected_procedures = [
        {"code": by_code[code].code, "name": by_code[code].name}
        for code in selected_codes
        if code in by_code
    ]
    return {
        "procedure_options": procedure_options,
        "selected_procedures": selected_procedures,
    }


def _patient_removal_context(selected: Any, selected_id: int, *, can_edit: bool) -> dict[str, bool]:
    """Calcula as flags de remoção (disponibilidade e liberação por reauth A-05)."""
    auth_session = g.auth_session
    can_remove_patient = bool(selected and selected_id and selected.is_active and can_edit)
    removal_unlocked = bool(
        can_remove_patient
        and auth_session
        and _legacy().auth_service.is_session_reauthenticated(
            auth_session.session, scope="patients:remove"
        )
    )
    return {"can_remove_patient": can_remove_patient, "removal_unlocked": removal_unlocked}


def _patient_panel_state(selected: Any, *, can_edit: bool) -> str:
    """Define o estado do painel: edição, removido (anonimizado) ou somente leitura."""
    if can_edit and (selected is None or selected.is_active):
        return "edit"
    if can_edit and selected is not None and not selected.is_active:
        return "removed"
    return "readonly"


def _patient_admin_units_context() -> dict[str, Any]:
    """Resolve o seletor de unidade (A-08): visível apenas para administradores."""
    auth_session = g.auth_session
    is_admin = auth_session is not None and auth_session.user.role == ROLE_ADMIN
    units = _legacy().auth_service.list_units(active_only=True) if is_admin else []
    return {"is_admin": is_admin, "units": units}


def _render_patient_form(
    *,
    query: dict[str, list[str]],
    form_data: dict[str, str] | None = None,
    selected_patient_id: int | None = None,
    error_message: str = "",
    status: str = "200 OK",
) -> Response:
    """Renderiza o formulário de cadastro/edição de paciente via Jinja (orquestrador)."""
    legacy = _legacy()
    auth_session = g.auth_session
    edit_id = selected_patient_id or web_support.int_or_none(web_support.single_value(query, "edit"))
    selected = legacy.patient_service.get_patient(edit_id) if edit_id is not None else None
    selected_id = selected.id if selected and selected.id is not None else 0
    can_edit = _can_edit_patients()

    form_values = _patient_form_values(selected)
    if form_data is not None:
        form_values.update(form_data)
    codes_value = form_values["procedure_codes"]

    html = render_template(
        "patients/form.html",
        active_path="/patients/new",
        flash_message=web_support.status_message(web_support.single_value(query, "status")),
        error_message=error_message or web_support.single_value(query, "error"),
        csrf_token=auth_session.session.csrf_token if auth_session else "",
        mode_label="Edição" if selected else "Novo",
        is_editing=selected is not None,
        panel_state=_patient_panel_state(selected, can_edit=can_edit),
        form_values=form_values,
        procedure_codes_value=codes_value,
        selected_id=selected_id,
        **_patient_photo_context(form_values, selected),
        **_patient_procedure_context(codes_value),
        **_patient_removal_context(selected, selected_id, can_edit=can_edit),
        **_patient_admin_units_context(),
    )
    return _html_response(html, status=status, allow_camera=True)


@operations_bp.route("/patients", methods=["GET"])
def patients_list() -> Response:
    """Listagem paginada de pacientes."""
    _require_permission("patients:view")
    raw_edit = request.args.get("edit", "").strip()
    edit_id = _int_or_none(raw_edit)
    if edit_id is not None:
        return _redirect_response(f"/patients/new?edit={edit_id}")
    if raw_edit:
        return _redirect_response("/patients")
    return _render_patients_list(query=_query_dict())


@operations_bp.route("/patients/new", methods=["GET"])
def patients_new_get() -> Response:
    """Formulário de cadastro/edição de paciente."""
    _require_permission("patients:edit")
    legacy = _legacy()
    raw_edit = request.args.get("edit", "").strip()
    edit_id = _int_or_none(raw_edit)
    if edit_id is not None and g.auth_session is not None:
        target = legacy.patient_service.get_patient(edit_id)
        if target is not None and not can_access_patient(g.auth_session.user, target.unit_id):
            return error_response("Acesso não autorizado.", status="403 Forbidden")
    return _render_patient_form(query=_query_dict())


_PATIENT_FORM_FIELDS = {
    "csrf_token", "patient_id", "full_name", "document_id", "medical_record",
    "attendance", "city", "district", "state", "doctor", "bed",
    "appointment_datetime", "same_registration", "cns", "sex", "marital_status",
    "apac_number", "apac_validity", "birth_date", "phone", "notes",
    "biometric_sample", "photo_data", "procedure_codes", "unit_id",
}

# Campos preservados (não sobrescritos com vazio) quando ausentes numa edição.
_PATIENT_OPTIONAL_FIELDS = (
    "attendance", "city", "district", "state", "doctor", "bed",
    "appointment_datetime", "same_registration", "cns", "sex", "marital_status",
    "apac_number", "apac_validity",
)


def _build_patient_payload(form: dict[str, str], *, is_editing: bool, auth_session) -> dict[str, Any]:
    """Monta o payload de create/update_patient a partir do formulário."""
    def field_value(field_name: str) -> str | None:
        if is_editing and field_name not in form:
            return None
        return form.get(field_name, "")

    payload: dict[str, Any] = {
        "full_name": form.get("full_name", ""),
        "document_id": form.get("document_id", ""),
        "medical_record": form.get("medical_record", ""),
        "birth_date": form.get("birth_date", ""),
        "phone": form.get("phone", ""),
        "notes": form.get("notes", ""),
        "biometric_sample": form.get("biometric_sample", ""),
        "photo_data": form.get("photo_data", ""),
        "procedure_codes": form.get("procedure_codes", ""),
    }
    for field_name in _PATIENT_OPTIONAL_FIELDS:
        payload[field_name] = field_value(field_name)
    payload.update(web_support.resolve_patient_unit_kwargs(form, auth_session, is_editing=is_editing))
    return payload


@operations_bp.route("/patients/new", methods=["POST"])
def patients_new_post() -> Response:
    """Cadastro/atualização de paciente."""
    form = _read_form()
    _require_csrf_from_form(form)
    _require_permission("patients:edit")
    legacy = _legacy()
    auth_session = g.auth_session
    try:
        ws.require_form_fields(form, _PATIENT_FORM_FIELDS)
    except ValueError as error:
        return _render_patient_form(
            query={}, form_data=form, error_message=str(error), status="400 Bad Request"
        )
    raw_patient_id = form.get("patient_id", "").strip()
    selected_patient_id = web_support.int_or_none(raw_patient_id)
    payload = _build_patient_payload(
        form, is_editing=bool(selected_patient_id), auth_session=auth_session
    )
    if raw_patient_id and selected_patient_id is None:
        return _render_patient_form(
            query={}, form_data=form,
            error_message="Identificador de paciente inválido.", status="400 Bad Request",
        )
    if selected_patient_id is not None and auth_session is not None:
        edit_target = legacy.patient_service.get_patient(selected_patient_id)
        if edit_target is not None and not can_access_patient(auth_session.user, edit_target.unit_id):
            return error_response("Acesso não autorizado.", status="403 Forbidden")
    try:
        if raw_patient_id and selected_patient_id is not None:
            patient = legacy.patient_service.update_patient(selected_patient_id, **payload)
            action = "patient.updated"
            operation = "update"
        else:
            patient = legacy.patient_service.create_patient(**payload)
            action = "patient.created"
            operation = "create"
    except ValueError as error:
        return _render_patient_form(
            query={}, form_data=form, selected_patient_id=selected_patient_id,
            error_message=str(error), status="400 Bad Request",
        )
    legacy._audit(
        actor_user_id=auth_session.user.id if auth_session else None,
        action=action, entity_type="patient", entity_id=patient.id,
        path=request.path, source=g.client_source, metadata={"operation": operation},
    )
    return _redirect_response("/patients?" + urlencode({"status": "saved"}))


@operations_bp.route("/patients/search", methods=["POST"])
def patients_search() -> Response:
    """Busca por nome/CPF/prontuário."""
    form = _read_form()
    _require_csrf_from_form(form)
    _require_permission("patients:view")
    try:
        ws.require_form_fields(form, {"csrf_token", "q"})
    except ValueError:
        return error_response("Solicitacao inválida.", status="400 Bad Request")
    return _render_patients_list(search_term=form.get("q", ""), query=_query_dict())


@operations_bp.route("/patients/remove", methods=["POST"])
def patients_remove() -> Response:
    """Anonimização (remoção lógica) de paciente. Exige reauth com binding ao alvo (A-05)."""
    form = _read_form()
    _require_csrf_from_form(form)
    _require_permission("patients:edit")
    legacy = _legacy()
    auth_session = g.auth_session
    patient_id = _int_or_none(form.get("patient_id", "").strip())
    next_path = f"/patients/new?edit={patient_id}" if patient_id is not None else "/patients"
    reauth_redirect = _require_recent_reauth_or_redirect(
        next_path=next_path, scope="patients:remove", target_id=patient_id or 0,
    )
    if reauth_redirect is not None:
        return reauth_redirect
    if patient_id is not None and auth_session is not None:
        target = legacy.patient_service.get_patient(patient_id)
        if target is not None and not can_access_patient(auth_session.user, target.unit_id):
            return error_response("Acesso não autorizado.", status="403 Forbidden")
    try:
        ws.require_form_fields(form, {"csrf_token", "patient_id"})
    except ValueError as error:
        return _render_patient_form(
            query={}, form_data=form, error_message=str(error), status="400 Bad Request"
        )
    if patient_id is None:
        return _render_patient_form(
            query={}, form_data=form,
            error_message="Identificador de paciente inválido.", status="400 Bad Request",
        )
    try:
        patient = legacy.patient_service.remove_patient_from_system(patient_id)
    except ValueError as error:
        return _render_patient_form(
            query={}, selected_patient_id=patient_id,
            error_message=str(error), status="400 Bad Request",
        )
    legacy._audit(
        actor_user_id=auth_session.user.id if auth_session else None,
        action="patient.removed", entity_type="patient", entity_id=patient.id,
        path=request.path, source=g.client_source,
        metadata={
            "operation": "remove", "scope": "patients:remove",
            "reason_hash": auth_session.session.reauth_reason_hash if auth_session else "",
        },
    )
    # A-05 single-use: queima a reauth após remoção bem-sucedida.
    if auth_session is not None:
        legacy.auth_service.clear_session_reauthentication(auth_session.session.id)
    return _redirect_response("/patients?" + urlencode({"status": "removed"}))


@operations_bp.route("/patients/<int:patient_id>/history", methods=["GET"])
def patients_history(patient_id: int) -> Response:
    """Histórico individual de presenças do paciente."""
    _require_permission("patients:view")
    _require_permission("records:view")
    legacy = _legacy()
    auth_session = g.auth_session
    patient = legacy.patient_service.get_patient(patient_id)
    if patient is None:
        return error_response("Paciente não encontrado.", status="404 Not Found")
    if auth_session is not None and not can_access_patient(auth_session.user, patient.unit_id):
        return error_response("Acesso não autorizado.", status="403 Forbidden")

    query = _query_dict()
    page = web_support.page_from_query(query)
    offset = (page - 1) * DEFAULT_PAGE_SIZE
    period = (web_support.single_value(query, "period") or "all").strip().lower() or "all"
    week_value = web_support.single_value(query, "week")
    month_value = web_support.single_value(query, "month")
    year_value = web_support.single_value(query, "year")
    reference = web_support.history_reference(
        period=period, week=week_value, month=month_value, year=year_value
    )
    records, total = legacy.attendance_service.page_patient_records(
        patient_id=patient_id, period=period, reference=reference,
        limit=DEFAULT_PAGE_SIZE, offset=offset,
    )
    period_labels = {
        "all": "Todo o histórico",
        "week": f"Semana {week_value or 'não informada'}",
        "month": f"Mês {month_value or 'não informado'}",
        "year": f"Ano {year_value or 'não informado'}",
    }
    rows = [
        {
            "check_in_at_label": format_datetime_pt_br(record.check_in_at),
            "status": record.status,
            "biometric_mode": record.biometric_mode,
            "notes": record.notes,
        }
        for record in records
    ]
    patient_photo = (
        patient.photo_data
        if patient.photo_data.startswith("data:image/jpeg;base64,")
        else ""
    )
    html = render_template(
        "patients/history.html",
        active_path="/patients",
        patient_id=patient.id,
        patient_full_name=patient.full_name,
        patient_photo=patient_photo,
        document_masked=web_support.mask_document(patient.document_id),
        medical_masked=web_support.mask_document(patient.medical_record),
        phone_masked=web_support.mask_phone(patient.phone),
        birth_label=format_date_pt_br(patient.birth_date),
        can_edit=bool(patient.is_active and _can_edit_patients()),
        period=period,
        week_value=week_value,
        month_value=month_value,
        year_value=year_value,
        selected_label=period_labels.get(period, "Todo o histórico"),
        records=rows,
        total=total,
        pagination_ctx=web_support.pagination_context(
            f"/patients/{patient.id}/history", page=page, total_items=total,
            query_params={
                "period": period, "week": week_value,
                "month": month_value, "year": year_value,
            },
        ),
    )
    return _html_response(html)


@operations_bp.route("/patients/<int:patient_id>/frequency-sheet", methods=["GET"])
def patients_frequency_sheet(patient_id: int) -> Response:
    """Ficha de frequência imprimível do paciente."""
    _require_permission("patients:view")
    _require_permission("records:view")
    legacy = _legacy()
    target = legacy.patient_service.get_patient(patient_id)
    if target is None:
        return error_response("Paciente não encontrado.", status="404 Not Found")
    if not can_access_patient(g.auth_session.user, target.unit_id):
        return error_response("Acesso não autorizado.", status="403 Forbidden")
    try:
        sheet = FrequencySheetService(
            patient_service=legacy.patient_service,
            attendance_service=legacy.attendance_service,
        ).build_for_patient(patient_id)
    except ValueError:
        return error_response("Paciente não encontrado.", status="404 Not Found")
    unit_id = sheet.patient.unit_id
    if unit_id != target.unit_id and not can_access_patient(g.auth_session.user, unit_id):
        return error_response("Acesso não autorizado.", status="403 Forbidden")
    unit = legacy.auth_service.get_unit(unit_id) if unit_id is not None else None
    fields = sheet.patient_fields
    html = render_template(
        "frequency_sheet.html",
        sheet=sheet,
        unit_name=unit.name if unit else "",
        patient_field_rows=list(zip(fields[:7], fields[7:], strict=True)),
        ident=dict(sheet.identification_fields),
        FREQUENCY_SHEET_STYLES_ROUTE=FREQUENCY_SHEET_STYLES_ROUTE,
        FREQUENCY_SHEET_SCRIPT_ROUTE=FREQUENCY_SHEET_SCRIPT_ROUTE,
    )
    return _html_response(html)


# ---------------------------------------------------------------------------
# /attendance
# ---------------------------------------------------------------------------


def _render_attendance(
    *,
    query: dict[str, list[str]],
    form_data: dict[str, str] | None = None,
    error_message: str = "",
    status: str = "200 OK",
) -> Response:
    """Monta a tela de presença (GET e re-render de erro do POST) via Jinja."""
    legacy = _legacy()
    auth_session = g.auth_session
    viewer_unit_id = web_support.viewer_unit_id(auth_session)
    patients = legacy.patient_service.list_patients_with_biometrics(viewer_unit_id=viewer_unit_id)
    # LGPD: o dropdown identifica o paciente por nome + sufixo mascarado do
    # documento/prontuário — o CPF completo nunca vai para o HTML da página.
    patient_options = [
        {
            "id": patient.id,
            "label": (
                f"{patient.full_name} ({web_support.mask_document(patient.document_id)} / "
                + (
                    web_support.mask_document(patient.medical_record)
                    if patient.medical_record
                    else "sem prontuário"
                )
                + ")"
            ),
        }
        for patient in patients
    ]
    receipt_id = web_support.int_or_none(web_support.single_value(query, "receipt"))
    csrf_token = auth_session.session.csrf_token if auth_session else ""
    form_values = {
        "patient_id": str(patients[0].id) if patients else "",
        "biometric_sample": "",
        "notes": "",
    }
    if form_data is not None:
        form_values.update(form_data)

    record = (
        legacy.attendance_service.get_record(receipt_id, viewer_unit_id=viewer_unit_id)
        if receipt_id
        else None
    )
    can_preview_receipt = bool(
        auth_session
        and legacy.auth_service.is_session_reauthenticated(
            auth_session.session,
            scope="receipts:view",
            target_id=record.id if record and record.id is not None else 0,
        )
    )
    receipt_text = "O comprovante do último atendimento confirmado aparecera aqui."
    if record and can_preview_receipt:
        try:
            receipt_text = legacy.attendance_service.read_receipt(record.exported_file)
        except ReceiptNotFoundError as error:
            receipt_text = str(error)
    elif record:
        receipt_text = (
            "Comprovante protegido. Reautentique a sessão para visualizar o texto completo "
            "ou abrir a versão integral."
        )
    receipt_reauth_href = ""
    if record and not can_preview_receipt:
        receipt_reauth_href = "/reauth?" + urlencode(
            {
                "next": f"/attendance?receipt={record.id}",
                "scope": "receipts:view",
                "target_id": str(record.id),
            }
        )

    html = render_template(
        "attendance.html",
        active_path="/attendance",
        flash_message=web_support.status_message(web_support.single_value(query, "status")),
        error_message=error_message or web_support.single_value(query, "error"),
        csrf_token=csrf_token,
        patient_options=patient_options,
        selected_patient_id=form_values["patient_id"],
        form_biometric_sample=form_values["biometric_sample"],
        form_notes=form_values["notes"],
        receipt_id_label=str(receipt_id or "-"),
        record_id=record.id if record else None,
        can_preview_receipt=can_preview_receipt,
        receipt_text=receipt_text,
        receipt_reauth_href=receipt_reauth_href,
    )
    return _html_response(html, status=status)


@operations_bp.route("/attendance", methods=["GET"])
def attendance_get() -> Response:
    """Tela de registro de presença com preview de comprovante."""
    _require_permission("attendance:create")
    return _render_attendance(query=_query_dict())


@operations_bp.route("/attendance", methods=["POST"])
def attendance_post() -> Response:
    """Registro de presença biométrica."""
    form = _read_form()
    _require_csrf_from_form(form)
    _require_permission("attendance:create")
    legacy = _legacy()
    auth_session = g.auth_session
    try:
        ws.require_form_fields(form, {"csrf_token", "patient_id", "biometric_sample", "notes"})
    except ValueError as error:
        return _render_attendance(
            query={}, form_data=form, error_message=str(error), status="400 Bad Request"
        )
    patient_id = web_support.int_or_none(form.get("patient_id", "").strip())
    if patient_id is None:
        return _render_attendance(
            query={},
            form_data=form,
            error_message="Paciente inválido para registrar a presença.",
            status="400 Bad Request",
        )
    if auth_session is not None:
        attendance_patient = legacy.patient_service.get_patient(patient_id)
        attendance_unit_id = attendance_patient.unit_id if attendance_patient is not None else None
        if not can_access_patient(auth_session.user, attendance_unit_id):
            html = render_template(
                "error.html",
                status="403 Forbidden",
                message="Acesso não autorizado.",
                error_message="Acesso não autorizado.",
                auth_session=None,
                active_path="",
            )
            return _html_response(html, status="403 Forbidden")
    try:
        record = legacy.attendance_service.register_attendance(
            patient_id=patient_id,
            biometric_sample=form.get("biometric_sample", ""),
            notes=form.get("notes", ""),
        )
    except ValueError as error:
        return _render_attendance(
            query={}, form_data=form, error_message=str(error), status="400 Bad Request"
        )
    legacy._audit(
        actor_user_id=auth_session.user.id if auth_session else None,
        action="attendance.recorded",
        entity_type="attendance_record",
        entity_id=record.id,
        path=request.path,
        source=g.client_source,
        metadata={"result": "confirmed"},
    )
    return _redirect_response("/attendance?" + urlencode({"status": "recorded", "receipt": record.id}))


# ---------------------------------------------------------------------------
# /records  e  /receipts/<id>.txt
# ---------------------------------------------------------------------------


@operations_bp.route("/records", methods=["GET"])
def records_list() -> Response:
    """Histórico geral de presenças."""
    _require_permission("records:view")
    legacy = _legacy()
    auth_session = g.auth_session
    query = _query_dict()
    viewer_unit_id = web_support.viewer_unit_id(auth_session)
    page = web_support.page_from_query(query)
    offset = (page - 1) * DEFAULT_PAGE_SIZE
    total = legacy.attendance_service.count_records(viewer_unit_id=viewer_unit_id)
    records = legacy.attendance_service.list_records(
        limit=DEFAULT_PAGE_SIZE, offset=offset, viewer_unit_id=viewer_unit_id
    )
    selected_id = web_support.int_or_none(web_support.single_value(query, "record"))
    selected = (
        legacy.attendance_service.get_record(selected_id, viewer_unit_id=viewer_unit_id)
        if selected_id
        else None
    )
    if selected is None and records:
        selected = records[0]

    can_preview_receipt = bool(
        auth_session
        and legacy.auth_service.is_session_reauthenticated(
            auth_session.session,
            scope="receipts:view",
            target_id=selected.id if selected and selected.id is not None else 0,
        )
    )
    receipt_text = "Quando houver um registro confirmado, o comprovante aparecera aqui."
    if selected and can_preview_receipt:
        try:
            receipt_text = legacy.attendance_service.read_receipt(selected.exported_file)
        except ReceiptNotFoundError as error:
            receipt_text = str(error)
    elif selected:
        receipt_text = (
            "Comprovante protegido. Reautentique a sessão para visualizar o preview do registro selecionado."
        )
    receipt_reauth_href = ""
    if selected and not can_preview_receipt:
        receipt_reauth_href = "/reauth?" + urlencode(
            {
                "next": f"/records?record={selected.id}",
                "scope": "receipts:view",
                "target_id": str(selected.id),
            }
        )

    rows = [
        {
            "id": record.id,
            "patient_name": record.patient_name,
            "check_in_at_label": format_datetime_pt_br(record.check_in_at),
            "status": record.status,
            "biometric_mode": record.biometric_mode,
            "is_selected": bool(selected and selected.id == record.id),
        }
        for record in records
    ]
    html = render_template(
        "records.html",
        active_path="/records",
        flash_message=web_support.status_message(web_support.single_value(query, "status")),
        records=rows,
        total=total,
        selected_id=selected.id if selected else None,
        selected_label=str(selected.id) if selected else "-",
        can_preview_receipt=can_preview_receipt,
        receipt_text=receipt_text,
        receipt_reauth_href=receipt_reauth_href,
        pagination_ctx=web_support.pagination_context("/records", page=page, total_items=total),
    )
    return _html_response(html)


@operations_bp.route("/receipts/<int:record_id>.txt", methods=["GET"])
def receipt_download(record_id: int) -> Response:
    """Download/preview do comprovante de presença (texto plano).

    Exige permissão ``receipts:view`` e reautenticação bindada ao ``record_id`` (A-05).
    """
    _require_permission("receipts:view")
    request_path = request.full_path.rstrip("?") if request.query_string else request.path
    reauth_redirect = _require_recent_reauth_or_redirect(
        next_path=request_path,
        scope="receipts:view",
        target_id=record_id,
    )
    if reauth_redirect is not None:
        return reauth_redirect
    legacy = _legacy()
    record = legacy.attendance_service.get_record(record_id)
    if record is None:
        return error_response("Comprovante não encontrado.", status="404 Not Found")
    if g.auth_session is not None:
        receipt_patient = legacy.patient_service.get_patient(record.patient_id)
        patient_unit_id = receipt_patient.unit_id if receipt_patient is not None else None
        if not can_access_patient(g.auth_session.user, patient_unit_id):
            return error_response("Acesso não autorizado.", status="403 Forbidden")
    try:
        content = legacy.attendance_service.read_receipt(record.exported_file)
    except ReceiptNotFoundError as error:
        return error_response(str(error), status="404 Not Found")
    legacy.audit_service.log_event(
        actor_user_id=g.auth_session.user.id if g.auth_session else None,
        action="receipt.viewed",
        entity_type="attendance_record",
        entity_id=record_id,
        route=request.path,
        source=g.client_source,
        metadata={
            "scope": "receipts:view",
            "reason_hash": g.auth_session.session.reauth_reason_hash if g.auth_session else "",
        },
    )
    response = make_response(content.encode("utf-8"), 200)
    response.status = "200 OK"
    response.headers["Content-Type"] = "text/plain; charset=utf-8"
    response.headers["Content-Disposition"] = (
        f'inline; filename="presenca_{record_id:08d}.txt"'
    )
    return response


# ---------------------------------------------------------------------------
# APIs JSON
# ---------------------------------------------------------------------------


@operations_bp.route("/api/patients", methods=["GET"])
def api_patients() -> Response:
    """API JSON paginada de pacientes."""
    _require_permission("api:read")
    _require_permission("patients:view")
    legacy = _legacy()
    from app.config import DEFAULT_PAGE_SIZE
    page = web_support.page_from_query(_query_dict())
    offset = (page - 1) * DEFAULT_PAGE_SIZE
    search = (request.args.get("q") or "").strip()
    viewer_unit_id = web_support.viewer_unit_id(g.auth_session)
    patients, total = legacy.patient_service.page_patients(
        search=search,
        limit=DEFAULT_PAGE_SIZE,
        offset=offset,
        viewer_unit_id=viewer_unit_id,
    )
    payload = {
        "items": [web_support.patient_to_dict(item) for item in patients],
        "page": page,
        "page_size": DEFAULT_PAGE_SIZE,
        "total": total,
    }
    return _json_response(payload)


@operations_bp.route("/api/records", methods=["GET"])
def api_records() -> Response:
    """API JSON paginada de registros de presença."""
    _require_permission("api:read")
    _require_permission("records:view")
    legacy = _legacy()
    from app.config import DEFAULT_PAGE_SIZE
    page = web_support.page_from_query(_query_dict())
    offset = (page - 1) * DEFAULT_PAGE_SIZE
    viewer_unit_id = web_support.viewer_unit_id(g.auth_session)
    records = legacy.attendance_service.list_records(
        limit=DEFAULT_PAGE_SIZE,
        offset=offset,
        viewer_unit_id=viewer_unit_id,
    )
    payload = {
        "items": [web_support.record_to_dict(item) for item in records],
        "page": page,
        "page_size": DEFAULT_PAGE_SIZE,
    }
    return _json_response(payload)
