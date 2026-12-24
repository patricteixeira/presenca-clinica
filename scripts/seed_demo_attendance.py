from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import APP_ENV
from app.services.attendance_repository import AttendanceRecordWriteData
from app.services.attendance_service import AttendanceService
from app.services.auth_common import _as_timestamp
from app.services.biometric import BiometricTemplate, MockBiometricProvider
from app.services.patient_service import PatientService
from scripts.seed_common import ensure_demo_seed_allowed
from scripts.seed_demo_patients import DEMO_PATIENT_NAMES, seed_demo_patients


DEMO_ATTENDANCE_MARKER = "DEMO-BIOMETRIA"

VISIT_DATES = tuple(
    datetime(year, month, day)
    for year, month in (
        (2025, 8),
        (2025, 9),
        (2025, 10),
        (2025, 11),
        (2025, 12),
        (2026, 1),
        (2026, 2),
        (2026, 3),
        (2026, 4),
        (2026, 5),
    )
    for day in (2, 7, 12)
)


def _existing_demo_notes(service: AttendanceService, patient_id: int) -> set[str]:
    return {
        record.notes
        for record in service.list_patient_records(patient_id=patient_id)
        if DEMO_ATTENDANCE_MARKER in record.notes
    }


def _record_note(kind: str, visit_index: int) -> str:
    return f"{DEMO_ATTENDANCE_MARKER} {kind} {visit_index:02d}/30"


def _event_timestamp(base_date: datetime, patient_index: int, visit_index: int) -> tuple[str, str]:
    entry_hour = 7 + ((patient_index + visit_index) % 8)
    entry_minute = ((patient_index * 3 + visit_index * 7) % 4) * 5
    entry_at = base_date.replace(hour=entry_hour, minute=entry_minute)
    exit_at = entry_at + timedelta(minutes=45 + ((patient_index + visit_index) % 6))
    return _as_timestamp(entry_at), _as_timestamp(exit_at)


def _create_attendance_record(
    service: AttendanceService,
    *,
    patient,
    check_in_at: str,
    status: str,
    notes: str,
) -> None:
    record_data = AttendanceRecordWriteData(
        patient_id=patient.id,
        check_in_at=check_in_at,
        biometric_score=1.0,
        biometric_mode=MockBiometricProvider.provider_name,
        status=status,
        notes=notes,
    )
    record_id = service.repository.create_record(record_data)
    exported_file: Path | None = None
    try:
        exported_file = service.receipt_archive.export_receipt(
            record_id=record_id,
            patient=patient,
            check_in_at=check_in_at,
            notes=notes,
            biometric_mode=record_data.biometric_mode,
            biometric_score=record_data.biometric_score,
        )
        service.repository.set_exported_file(
            record_id,
            service.receipt_archive.to_stored_receipt_path(exported_file),
        )
    except (OSError, RuntimeError, ValueError):
        if exported_file is not None and exported_file.exists():
            exported_file.unlink()
        service.repository.delete_record(record_id)
        raise


def seed_demo_attendance() -> tuple[int, int]:
    # O guard vem ANTES de qualquer serviço: nada toca o banco se ele recusar.
    # (seed_demo_patients repete a checagem, mas o APP_ENV patchado em testes é
    # o deste módulo — cada script valida o próprio ambiente.)
    ensure_demo_seed_allowed(
        app_env=APP_ENV,
        allow_flag=os.getenv("APP_ALLOW_DEMO_SEED", ""),
    )
    seed_demo_patients()
    patient_service = PatientService(initialize_runtime=True)
    attendance_service = AttendanceService(initialize_runtime=True)
    biometric_provider = MockBiometricProvider()
    created = 0
    skipped = 0

    for patient_index, _ in enumerate(DEMO_PATIENT_NAMES, start=1):
        document_id = f"CPF-DEMO-{patient_index:06d}"
        patients, total = patient_service.page_patients(
            search=document_id,
            limit=1,
            offset=0,
        )
        if total != 1 or not patients:
            raise RuntimeError(f"Paciente demo nao encontrado: {document_id}")

        patient = patients[0]
        template = BiometricTemplate.from_json(patient.biometric_template or "")
        sample = f"bio-demo-{patient_index:06d}"
        verification = biometric_provider.verify(sample, template)
        if not verification.matched:
            raise RuntimeError(f"Biometria demo invalida para {document_id}")

        existing_notes = _existing_demo_notes(attendance_service, patient.id)
        for visit_index, visit_date in enumerate(VISIT_DATES, start=1):
            entry_note = _record_note("ENTRADA", visit_index)
            exit_note = _record_note("SAIDA", visit_index)
            entry_at, exit_at = _event_timestamp(visit_date, patient_index, visit_index)

            if entry_note in existing_notes:
                skipped += 1
            else:
                _create_attendance_record(
                    attendance_service,
                    patient=patient,
                    check_in_at=entry_at,
                    status="ENTRADA",
                    notes=entry_note,
                )
                created += 1

            if exit_note in existing_notes:
                skipped += 1
            else:
                _create_attendance_record(
                    attendance_service,
                    patient=patient,
                    check_in_at=exit_at,
                    status="SAIDA",
                    notes=exit_note,
                )
                created += 1

    return created, skipped


if __name__ == "__main__":
    created_count, skipped_count = seed_demo_attendance()
    print(f"Presencas demo: {created_count} criadas, {skipped_count} ja existiam.")
