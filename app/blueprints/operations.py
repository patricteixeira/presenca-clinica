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
from app.config import APP_ENV, designated_approvers
from app.services.attendance_service import RepeatedAttendance
from app import web_support
from app.blueprints.access import require_csrf_from_form, require_permission, require_recent_reauth_or_redirect
from app.config import DEFAULT_PAGE_SIZE
from app.database import business_transaction
from app.formatting import format_date_pt_br, format_datetime_pt_br
from app.services.attendance_receipts import ReceiptNotFoundError
from app.services.auth_common import ROLE_ADMIN, can_access_patient
from app.services.frequency_sheet_service import FrequencySheetService
from app.web_common import FREQUENCY_SHEET_SCRIPT_ROUTE, FREQUENCY_SHEET_STYLES_ROUTE
from app.web_render import error_response, html_response, redirect_response

if TYPE_CHECKING:
    from app.web import PresencaClinicaWebApp

operations_bp = Blueprint("operations", __name__)

PATIENTS_PAGE_SIZE = 10


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _legacy() -> "PresencaClinicaWebApp":
    return current_app.config["LEGACY_APP"]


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
    require_permission("dashboard:view")
    legacy = _legacy()
    viewer_unit_id = web_support.viewer_unit_id(g.auth_session)
    recent = legacy.attendance_service.list_records(limit=5, offset=0, viewer_unit_id=viewer_unit_id)
    recent_records = [
        {
            "id": record.id,
            "patient_name": record.patient_name,
            "check_in_at_label": format_datetime_pt_br(record.check_in_at),
        }
        for record in recent
    ]
    html = render_template(
        "dashboard.html",
        active_path="/",
        recent_records=recent_records,
    )
    return html_response(html)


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
    search = search_term.strip()
    page = web_support.page_from_query(query)
    offset = (page - 1) * PATIENTS_PAGE_SIZE
    viewer_unit_id = web_support.viewer_unit_id(auth_session)
    patients, total = legacy.patient_service.page_patient_summaries(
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

        ),
    )
    return html_response(html)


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
    selected = legacy.patient_service.get_patient(
        edit_id, purpose="edit", viewer_unit_id=web_support.viewer_unit_id(auth_session)
    ) if edit_id is not None else None
    if selected and (not auth_session or not can_access_patient(auth_session.user, selected.unit_id)):
        abort(403)
    selected_id = selected.id if selected and selected.id is not None else 0
    g.read_target = ("patient", selected_id or None)
    can_edit = _can_edit_patients()

    form_values = _patient_form_values(selected)
    if form_data is not None:
        form_values.update(form_data)
        form_values["biometric_sample"] = ""
        form_values["photo_data"] = ""
    codes_value = form_values["procedure_codes"]

    html = render_template(
        "patients/form.html",
        active_path="/patients/new",
        flash_message=web_support.status_message(web_support.single_value(query, "status")),
        error_message=error_message or web_support.single_value(query, "error"),
        csrf_token=auth_session.session.csrf_token if auth_session else "",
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
    return html_response(html, status=status, allow_camera=True)


@operations_bp.route("/patients", methods=["GET"])
def patients_list() -> Response:
    """Listagem paginada de pacientes."""
    require_permission("patients:view")
    raw_edit = request.args.get("edit", "").strip()
    edit_id = web_support.int_or_none(raw_edit)
    if edit_id is not None:
        return redirect_response(f"/patients/new?edit={edit_id}")
    if raw_edit:
        return redirect_response("/patients")
    return _render_patients_list(query=request.args.to_dict(flat=False))


@operations_bp.route("/patients/new", methods=["GET"])
def patients_new_get() -> Response:
    """Formulário de cadastro/edição de paciente."""
    require_permission("patients:edit")
    legacy = _legacy()
    raw_edit = request.args.get("edit", "").strip()
    edit_id = web_support.int_or_none(raw_edit)
    if edit_id is not None and g.auth_session is not None:
        target = legacy.patient_service.get_patient(edit_id, purpose="scope")
        if target is not None and not can_access_patient(g.auth_session.user, target.unit_id):
            return error_response("Acesso não autorizado.", status="403 Forbidden")
    return _render_patient_form(query=request.args.to_dict(flat=False))


_PATIENT_FORM_FIELDS = {
    "csrf_token", "patient_id", "full_name", "document_id", "medical_record",
    "attendance", "city", "district", "state", "doctor", "bed",
    "appointment_datetime", "same_registration", "cns", "sex", "marital_status",
    "apac_number", "apac_validity", "birth_date", "phone", "notes",
    "biometric_sample", "photo_data", "procedure_codes", "unit_id", "next_action",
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
    form = request.form.to_dict()
    require_csrf_from_form(form)
    require_permission("patients:edit")
    legacy = _legacy()
    auth_session = g.auth_session
    try:
        ws.require_form_fields(form, _PATIENT_FORM_FIELDS)
    except ValueError as error:
        return _render_patient_form(
            query={}, form_data=form, error_message=str(error), status="400 Bad Request"
        )
    continue_to_attendance = _continue_to_attendance(form)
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
        edit_target = legacy.patient_service.get_patient(selected_patient_id, purpose="scope")
        if edit_target is not None and not can_access_patient(auth_session.user, edit_target.unit_id):
            return error_response("Acesso não autorizado.", status="403 Forbidden")
    photo = form.get("photo_data", "")
    if photo and not legacy.auth_service.controls.reserve_photo(g.auth_session.user.id, len(photo.encode("utf-8"))):
        abort(429)
    try:
        with business_transaction(legacy.patient_service.database_path):
            saved_id = _save_patient(legacy, auth_session, selected_patient_id, payload)
    except ValueError as error:
        return _render_patient_form(
            query={}, form_data=form, selected_patient_id=selected_patient_id,
            error_message=str(error), status="400 Bad Request",
        )
    if continue_to_attendance:
        return redirect_response(f"/patients/{saved_id}/attendance")
    return redirect_response("/patients?status=saved")


def _continue_to_attendance(form: dict[str, str]) -> bool:
    action = form.get("next_action", "")
    if not action:
        return False
    if action != "attendance":
        abort(400)
    require_permission("attendance:create")
    return True


def _save_patient(legacy, auth_session, selected_patient_id, payload) -> int:
    if selected_patient_id is not None:
        patient = legacy.patient_service.update_patient(
            selected_patient_id, viewer_unit_id=web_support.viewer_unit_id(auth_session), **payload
        )
        action = "patient.updated"
        operation = "update"
    else:
        patient = legacy.patient_service.create_patient(**payload)
        action = "patient.created"
        operation = "create"
    legacy._audit(
        actor_user_id=auth_session.user.id if auth_session else None,
        action=action, entity_type="patient", entity_id=patient.id,
        path=request.path, source=g.client_source, metadata={"operation": operation},
    )
    return patient.id


@operations_bp.route("/patients/search", methods=["POST"])
def patients_search() -> Response:
    """Busca por nome/CPF/prontuário."""
    form = request.form.to_dict()
    require_csrf_from_form(form)
    require_permission("patients:view")
    try:
        ws.require_form_fields(form, {"csrf_token", "q"})
    except ValueError:
        return error_response("Solicitacao inválida.", status="400 Bad Request")
    if len(form.get("q", "")) > 120:
        abort(400)
    return _render_patients_list(search_term=form.get("q", ""), query=request.args.to_dict(flat=False))


@operations_bp.route("/patients/remove", methods=["POST"])
def patients_remove() -> Response:
    """Anonimização (remoção lógica) de paciente. Exige reauth com binding ao alvo (A-05)."""
    form = request.form.to_dict()
    require_csrf_from_form(form)
    require_permission("patients:edit")
    legacy = _legacy()
    auth_session = g.auth_session
    patient_id = web_support.int_or_none(form.get("patient_id", "").strip())
    next_path = f"/patients/new?edit={patient_id}" if patient_id is not None else "/patients"
    reauth_redirect = require_recent_reauth_or_redirect(
        next_path=next_path, scope="patients:remove", target_id=patient_id or 0,
    )
    if reauth_redirect is not None:
        return reauth_redirect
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
    target = legacy.patient_service.get_patient(patient_id, purpose="scope")
    if target is not None and not can_access_patient(auth_session.user, target.unit_id):
        return error_response("Acesso não autorizado.", status="403 Forbidden")
    if APP_ENV == "production" and not legacy.auth_service.controls.approve(
        "patient", patient_id, auth_session.user.id, designated=designated_approvers()
    ):
        legacy._audit(actor_user_id=auth_session.user.id, action="patient.removal_pending", entity_type="patient",
                      entity_id=patient_id, path=request.path, source=g.client_source)
        return redirect_response("/patients?status=pending_approval")
    try:
        legacy.patient_service.remove_patient_from_system(
            patient_id, viewer_unit_id=web_support.viewer_unit_id(auth_session),
            approved_revision=target.updated_at if target and APP_ENV == "production" else None,
            on_removed=_audit_removal,
        )
    except ValueError as error:
        return _render_patient_form(
            query={}, selected_patient_id=patient_id,
            error_message=str(error), status="400 Bad Request",
        )
    return redirect_response("/patients?" + urlencode({"status": "removed"}))


def _audit_removal(patient_id: int) -> None:
    legacy = _legacy()
    auth_session = g.auth_session
    legacy._audit(
        actor_user_id=auth_session.user.id if auth_session else None,
        action="patient.removed", entity_type="patient", entity_id=patient_id,
        path=request.path, source=g.client_source,
        metadata={
            "operation": "remove", "scope": "patients:remove",
            "reason_hash": auth_session.session.reauth_reason_hash if auth_session else "",
        },
    )
    # A-05 single-use: queima a reauth após remoção bem-sucedida.
    legacy.auth_service.clear_session_reauthentication(auth_session.session.id)


@operations_bp.route("/patients/<int:patient_id>/history", methods=["GET"])
def patients_history(patient_id: int) -> Response:
    """Histórico individual de presenças do paciente."""
    require_permission("patients:view")
    require_permission("records:view")
    legacy = _legacy()
    auth_session = g.auth_session
    patient = legacy.patient_service.get_patient(
        patient_id, purpose="history", viewer_unit_id=web_support.viewer_unit_id(auth_session)
    )
    if patient is None:
        return error_response("Paciente não encontrado.", status="404 Not Found")
    if auth_session is not None and not can_access_patient(auth_session.user, patient.unit_id):
        return error_response("Acesso não autorizado.", status="403 Forbidden")

    query = request.args.to_dict(flat=False)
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
    return html_response(html)


@operations_bp.route("/patients/<int:patient_id>/frequency-sheet", methods=["GET"])
def patients_frequency_sheet(patient_id: int) -> Response:
    """Ficha de frequência imprimível do paciente."""
    require_permission("patients:view")
    require_permission("records:view")
    legacy = _legacy()
    target = legacy.patient_service.get_patient(patient_id, purpose="scope")
    if target is None:
        return error_response("Paciente não encontrado.", status="404 Not Found")
    if not can_access_patient(g.auth_session.user, target.unit_id):
        return error_response("Acesso não autorizado.", status="403 Forbidden")
    try:
        sheet = FrequencySheetService(
            patient_service=legacy.patient_service,
            attendance_service=legacy.attendance_service,
        ).build_for_patient(patient_id, viewer_unit_id=web_support.viewer_unit_id(g.auth_session))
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
    return html_response(html)


# ---------------------------------------------------------------------------
# /attendance
# ---------------------------------------------------------------------------


def _receipt_context(record, next_path: str) -> dict[str, Any]:
    """A prévia e a abertura do comprovante exigem a mesma liberação por registro."""
    if not record:
        return {"receipt_text": "Nenhum registro selecionado."}
    if not _legacy().auth_service.is_session_reauthenticated(
        g.auth_session.session, scope="receipts:view", target_id=record.id,
    ):
        params = {"next": next_path, "scope": "receipts:view", "target_id": str(record.id)}
        return {
            "receipt_reauth_href": "/reauth?" + urlencode(params),
            "receipt_text": "Comprovante protegido. Reautentique a sessão para consultar o conteúdo.",
            "can_preview_receipt": False,
        }
    try:
        text = _legacy().attendance_service.read_record_receipt(record)
    except ReceiptNotFoundError as error:
        text = str(error)
    return {"can_preview_receipt": True, "receipt_text": text}


def _selection(patient_id: int) -> dict[str, Any] | None:
    patient = _legacy().patient_service.get_attendance_candidate(
        patient_id, viewer_unit_id=web_support.viewer_unit_id(g.auth_session)
    )
    if not patient:
        return None
    return {
        "id": patient.id,
        "name": patient.full_name,
        "document": web_support.mask_document(patient.document_id),
        "medical": web_support.mask_document(patient.medical_record) if patient.medical_record else "",
    }


def _render_attendance(*, patient=None, record=None, notes: str = "", error_message: str = "") -> Response:
    html = render_template(
        "attendance.html", active_path="/attendance", csrf_token=g.auth_session.session.csrf_token,
        patient=patient, form_notes=notes, error_message=error_message,
        record_id=record.id if record else None,
        patient_name=record.patient_name if record else "",
        check_in=format_datetime_pt_br(record.check_in_at) if record else "",
        **_receipt_context(record, f"/attendance?receipt={record.id}" if record else ""),
    )
    return html_response(html, status="400 Bad Request" if error_message else "200 OK")


@operations_bp.get("/patients/<int:patient_id>/attendance")
def select_for_attendance(patient_id: int) -> Response:
    """A seleção é uma leitura. O registro exige nova conferência no envio."""
    require_permission("attendance:create")
    require_permission("patients:view")
    patient = _selection(patient_id)
    if not patient:
        return error_response("Paciente indisponível para atendimento.", status="404 Not Found")
    return _render_attendance(patient=patient)


@operations_bp.get("/attendance")
def attendance_get() -> Response:
    require_permission("attendance:create")
    receipt_id = web_support.int_or_none(request.args.get("receipt", ""))
    if not receipt_id:
        return _render_attendance()
    require_permission("receipts:view")
    record = _legacy().attendance_service.get_record(
        receipt_id, viewer_unit_id=web_support.viewer_unit_id(g.auth_session)
    )
    g.read_target = ("attendance_record", record.id if record else None)
    return _render_attendance(record=record)


@operations_bp.route("/attendance", methods=["POST"])
def attendance_post() -> Response:
    """Registro de presença biométrica."""
    form = request.form.to_dict()
    require_csrf_from_form(form)
    require_permission("attendance:create")
    legacy = _legacy()
    auth_session = g.auth_session
    try:
        ws.require_form_fields(form, {"csrf_token", "patient_id", "biometric_sample", "notes"})
    except ValueError as error:
        return _render_attendance(error_message=str(error))
    patient_id = web_support.int_or_none(form.get("patient_id", "").strip())
    if patient_id is None:
        return _render_attendance(error_message="Paciente inválido para registrar a presença.")
    attendance_patient = legacy.patient_service.get_patient(patient_id, purpose="scope")
    if not attendance_patient or not can_access_patient(auth_session.user, attendance_patient.unit_id):
        abort(403)
    limits = legacy.auth_service.lockouts
    if limits.locked_until("biometry", str(patient_id), g.client_source):
        abort(429)
    try:
        record = legacy.attendance_service.register_attendance(
            minimum_interval_seconds=3,
            on_recorded=lambda record_id: _audit_attendance(patient_id, record_id),
            viewer_unit_id=web_support.viewer_unit_id(auth_session),
            patient_id=patient_id,
            biometric_sample=form.get("biometric_sample", ""),
            notes=form.get("notes", ""),
        )
    except RepeatedAttendance:
        abort(429)
    except ValueError as error:
        limits.register_failure("biometry", str(patient_id), g.client_source)
        legacy._audit(actor_user_id=auth_session.user.id if auth_session else None,
                      action="attendance.refused", status="failure",
                      path=request.path, source=g.client_source, entity_type="patient", entity_id=patient_id)
        return _render_attendance(patient=_selection(patient_id), notes=form.get("notes", ""), error_message=str(error))
    return redirect_response("/attendance?" + urlencode({"status": "recorded", "receipt": record.id}))


# ---------------------------------------------------------------------------
# /records  e  /receipts/<id>.txt
# ---------------------------------------------------------------------------


def _audit_attendance(patient_id: int, record_id: int) -> None:
    legacy = _legacy()
    auth_session = g.auth_session
    legacy.auth_service.lockouts.clear_failures("biometry", username=str(patient_id))
    legacy._audit(
        actor_user_id=auth_session.user.id if auth_session else None,
        action="attendance.recorded",
        entity_type="attendance_record",
        entity_id=record_id,
        path=request.path,
        source=g.client_source,
        metadata={"result": "confirmed"},
    )


@operations_bp.route("/records", methods=["GET"])
def records_list() -> Response:
    """Histórico geral de presenças."""
    require_permission("records:view")
    legacy = _legacy()
    auth_session = g.auth_session
    query = request.args.to_dict(flat=False)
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
    g.read_target = ("attendance_record", selected.id if selected else None)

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
        **_receipt_context(selected, f"/records?record={selected.id}" if selected else ""),
        pagination_ctx=web_support.pagination_context("/records", page=page, total_items=total),
    )
    return html_response(html)


@operations_bp.route("/receipts/<int:record_id>.txt", methods=["GET"])
def receipt_download(record_id: int) -> Response:
    """Download/preview do comprovante de presença (texto plano).

    Exige permissão ``receipts:view`` e reautenticação bindada ao ``record_id`` (A-05).
    """
    require_permission("receipts:view")
    request_path = request.full_path.rstrip("?") if request.query_string else request.path
    reauth_redirect = require_recent_reauth_or_redirect(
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
        receipt_patient = legacy.patient_service.get_patient(record.patient_id, purpose="scope")
        patient_unit_id = receipt_patient.unit_id if receipt_patient is not None else None
        if not can_access_patient(g.auth_session.user, patient_unit_id):
            return error_response("Acesso não autorizado.", status="403 Forbidden")
    try:
        content = legacy.attendance_service.read_record_receipt(record)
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


def _api_search_term() -> str:
    if set(request.form) != {"csrf_token", "q"} or len(request.form["q"]) > 120:
        abort(400)
    return request.form["q"].strip()


@operations_bp.post("/api/patients/search")
@operations_bp.route("/api/patients", methods=["GET"])
def api_patients() -> Response:
    """API JSON paginada de pacientes."""
    require_permission("api:read")
    require_permission("patients:view")
    legacy = _legacy()
    from app.config import DEFAULT_PAGE_SIZE
    page = web_support.page_from_query(request.args.to_dict(flat=False))
    offset = (page - 1) * DEFAULT_PAGE_SIZE
    search = ""
    if request.method == "POST":
        require_csrf_from_form(request.form.to_dict())
        search = _api_search_term()
    viewer_unit_id = web_support.viewer_unit_id(g.auth_session)
    patients, total = legacy.patient_service.page_patient_summaries(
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
    require_permission("api:read")
    require_permission("records:view")
    legacy = _legacy()
    from app.config import DEFAULT_PAGE_SIZE
    page = web_support.page_from_query(request.args.to_dict(flat=False))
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
