"""Consolida dados da ficha de frequência individual."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime

from app.formatting import format_date_pt_br, format_datetime_pt_br
from app.models import AttendanceRecord, Patient
from app.services.auth_common import _parse_timestamp
from app.services.attendance_service import AttendanceService
from app.services.patient_service import PatientService


@dataclass(frozen=True, slots=True)
class FrequencySheetAttendanceRow:
    sequence: int
    date: str
    entry_time: str
    entry_digital_signature_value: str
    exit_time: str
    exit_digital_signature_value: str
    procedure: str
    observation: str


@dataclass(frozen=True, slots=True)
class FrequencySheetData:
    patient: Patient
    date_time: str
    patient_fields: tuple[tuple[str, str], ...]
    identification_fields: tuple[tuple[str, str], ...]
    authorization_patient_name: str
    primary_procedure: str
    secondary_procedures: str
    attendance_rows: tuple[FrequencySheetAttendanceRow, ...]


class FrequencySheetService:
    """Monta a ficha imprimível sem acoplar regra de presença ao HTML."""

    def __init__(
        self,
        *,
        patient_service: PatientService,
        attendance_service: AttendanceService,
    ) -> None:
        self.patient_service = patient_service
        self.attendance_service = attendance_service

    def build_for_patient(self, patient_id: int) -> FrequencySheetData:
        patient = self.patient_service.get_patient(patient_id)
        if patient is None:
            raise ValueError("Paciente não encontrado.")

        records = sorted(
            self.attendance_service.list_patient_records(patient_id=patient_id),
            key=lambda record: record.check_in_at,
        )
        procedure_names = tuple(
            f"{procedure.code} - {procedure.name}"
            for procedure in patient.procedures
        )
        procedure_for_rows = "; ".join(procedure_names)
        digital_signature_value = self._digital_signature_value(patient)
        attendance_rows = self._attendance_rows(
            records=records,
            procedure=procedure_for_rows,
            digital_signature_value=digital_signature_value,
        )

        return FrequencySheetData(
            patient=patient,
            date_time=patient.appointment_datetime,
            patient_fields=(
                ("Atendimento", patient.attendance),
                ("Paciente", patient.full_name),
                ("Nascimento", format_date_pt_br(patient.birth_date, short_year=False)),
                ("Idade", self._age(patient.birth_date)),
                ("Cidade", patient.city),
                ("Médico", patient.doctor),
                ("Leito", patient.bed),
                ("Matrícula SAME", patient.same_registration),
                ("CNS", patient.cns),
                ("Prontuário", patient.medical_record),
                ("Sexo", patient.sex),
                ("Estado civil", patient.marital_status),
                ("Bairro", patient.district),
                ("Estado", patient.state),
            ),
            identification_fields=(
                ("Nome", patient.full_name),
                ("Mãe", ""),
                ("CNS", patient.cns),
                ("Validade APAC", patient.apac_validity),
                ("Número da APAC", patient.apac_number),
                ("Prontuário", patient.medical_record),
            ),
            authorization_patient_name=patient.full_name,
            primary_procedure=procedure_names[0] if procedure_names else "",
            secondary_procedures="; ".join(procedure_names[1:]),
            attendance_rows=attendance_rows,
        )

    def _attendance_rows(
        self,
        *,
        records: list[AttendanceRecord],
        procedure: str,
        digital_signature_value: str,
    ) -> tuple[FrequencySheetAttendanceRow, ...]:
        used_exit_keys: set[tuple[str, int]] = set()
        paired_records: list[tuple[AttendanceRecord | None, AttendanceRecord | None]] = []

        for record in records:
            record_key = self._record_key(record)
            if self._is_exit_record(record):
                if record_key not in used_exit_keys:
                    paired_records.append((None, record))
                continue

            if self._is_entry_record(record):
                exit_record = self._matching_exit_record(
                    entry_record=record,
                    records=records,
                    used_exit_keys=used_exit_keys,
                )
                if exit_record is not None:
                    used_exit_keys.add(self._record_key(exit_record))
                paired_records.append((record, exit_record))
                continue

            paired_records.append((record, None))

        return tuple(
            self._attendance_row(
                sequence=index,
                entry_record=entry_record,
                exit_record=exit_record,
                procedure=procedure,
                digital_signature_value=digital_signature_value,
            )
            for index, (entry_record, exit_record) in enumerate(paired_records, start=1)
        )

    def _matching_exit_record(
        self,
        *,
        entry_record: AttendanceRecord,
        records: list[AttendanceRecord],
        used_exit_keys: set[tuple[str, int]],
    ) -> AttendanceRecord | None:
        entry_at = self._parsed_timestamp(entry_record.check_in_at)
        if entry_at is None:
            return None
        entry_date = format_date_pt_br(entry_record.check_in_at, short_year=False)

        for candidate in records:
            candidate_key = self._record_key(candidate)
            if candidate_key in used_exit_keys or not self._is_exit_record(candidate):
                continue
            exit_at = self._parsed_timestamp(candidate.check_in_at)
            if exit_at is None:
                continue
            diff_minutes = (exit_at - entry_at).total_seconds() / 60
            if not 0 <= diff_minutes <= 50:
                continue
            exit_date = format_date_pt_br(candidate.check_in_at, short_year=False)
            if exit_date == entry_date:
                return candidate
        return None

    def _attendance_row(
        self,
        *,
        sequence: int,
        entry_record: AttendanceRecord | None,
        exit_record: AttendanceRecord | None,
        procedure: str,
        digital_signature_value: str,
    ) -> FrequencySheetAttendanceRow:
        reference_record = entry_record or exit_record
        return FrequencySheetAttendanceRow(
            sequence=sequence,
            date=format_date_pt_br(reference_record.check_in_at, short_year=False)
            if reference_record
            else "",
            entry_time=self._time_from_timestamp(entry_record.check_in_at)
            if entry_record
            else "",
            entry_digital_signature_value=digital_signature_value if entry_record else "",
            exit_time=self._time_from_timestamp(exit_record.check_in_at)
            if exit_record
            else "",
            exit_digital_signature_value=digital_signature_value if exit_record else "",
            procedure=procedure,
            observation=self._combined_observation(entry_record, exit_record),
        )

    @staticmethod
    def _record_key(record: AttendanceRecord) -> tuple[str, int]:
        if record.id is not None:
            return ("db", int(record.id))
        return ("obj", id(record))

    @staticmethod
    def _is_entry_record(record: AttendanceRecord) -> bool:
        return record.status.strip().upper() == "ENTRADA"

    @staticmethod
    def _is_exit_record(record: AttendanceRecord) -> bool:
        return record.status.strip().upper() in {"SAIDA", "SAÍDA"}

    @staticmethod
    def _parsed_timestamp(value: str):
        try:
            return _parse_timestamp(value)
        except ValueError:
            return None

    @staticmethod
    def _combined_observation(
        entry_record: AttendanceRecord | None,
        exit_record: AttendanceRecord | None,
    ) -> str:
        notes = tuple(
            record.notes
            for record in (entry_record, exit_record)
            if record is not None and record.notes
        )
        return " / ".join(dict.fromkeys(notes))

    @staticmethod
    def _digital_signature_value(patient: Patient) -> str:
        if not patient.biometric_template:
            return ""
        digest = hashlib.sha256(patient.biometric_template.encode("utf-8")).hexdigest()
        return str(int(digest[:16], 16)).zfill(12)[:12]

    @staticmethod
    def _time_from_timestamp(value: str) -> str:
        formatted = format_datetime_pt_br(value)
        if " " not in formatted:
            return ""
        return formatted.rsplit(" ", 1)[1]

    @staticmethod
    def _age(value: str) -> str:
        clean = (value or "").strip()
        if not clean:
            return ""
        for date_format in ("%d/%m/%Y", "%d/%m/%y"):
            try:
                birth_date = datetime.strptime(clean, date_format).date()
                today = date.today()
                age = today.year - birth_date.year
                if (today.month, today.day) < (birth_date.month, birth_date.day):
                    age -= 1
                return str(age)
            except ValueError:
                continue
        return ""
