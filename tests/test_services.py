"""Testes de caracterizacao dos serviços centrais de pacientes e presença."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from pathlib import Path
import shutil
from unittest.mock import patch

from app.config import DEFAULT_PAGE_SIZE, MAX_NOTES_LENGTH
from app.services.attendance_receipts import ReceiptNotFoundError
from app.services.attendance_repository import AttendanceRecordWriteData
from app.services.attendance_service import AttendanceService
from app.services.auth_common import _as_timestamp
from app.services.biometric import MockBiometricProvider
from app.services.data_protection import DataProtector
from app.services.frequency_sheet_service import FrequencySheetService
from app.services.patient_service import PatientService
from tests.photo_helpers import PHOTO_DATA_URL
from tests.postgres_helpers import drop_test_schema, require_postgres_url


class ServiceFlowTests(unittest.TestCase):
    """Congela as regras de negócio antes de refatoracoes mais profundas nos serviços."""

    DATABASE_NAMES = (
        "test.db",
        "recent_listing.db",
        "search_lookup.db",
        "document_lookup.db",
        "medical_record_lookup.db",
        "fallback.db",
    )

    def setUp(self) -> None:
        """Prepara o ambiente isolado necessário para cada teste."""
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        self.base_path = temp_root / self._testMethodName
        if self.base_path.exists():
            shutil.rmtree(self.base_path, ignore_errors=True)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.database_path = self.base_path / "test.db"
        self.exports_dir = self.base_path / "exports"
        self.provider = MockBiometricProvider()
        require_postgres_url()
        self._drop_test_schemas()
        self.patient_service = PatientService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
            initialize_runtime=True,
        )
        self.attendance_service = AttendanceService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
            initialize_runtime=True,
        )

    def tearDown(self) -> None:
        """Remove os artefatos temporários e dropa todos os schemas criados pelo teste (B-02)."""
        self._drop_test_schemas()
        shutil.rmtree(self.base_path, ignore_errors=True)

    def _drop_test_schemas(self) -> None:
        for database_name in self.DATABASE_NAMES:
            drop_test_schema(self.base_path / database_name)

    def _create_record_with_timestamp(
        self,
        *,
        patient_id: int,
        check_in_at: datetime,
        notes: str,
        status: str = "CONFIRMADO",
        biometric_mode: str = "mock-provider",
        biometric_score: float = 0.98,
    ) -> int:
        """Cria um registro de presença usando um timestamp controlado para o teste."""
        return self.attendance_service.repository.create_record(
            AttendanceRecordWriteData(
                patient_id=patient_id,
                check_in_at=_as_timestamp(check_in_at),
                biometric_score=biometric_score,
                biometric_mode=biometric_mode,
                status=status,
                notes=notes,
            )
        )

    def test_l3_remove_requires_approved_revision(self) -> None:
        patient = self.patient_service.create_patient(full_name="Cadastro Teste", document_id="DOC123",
                                                      birth_date="", phone="", notes="", biometric_sample="teste")
        self.assertRaises(PermissionError, self.patient_service.remove_patient_from_system,
                          patient.id, approved_revision="versão anterior")
        self.assertTrue(self.patient_service.get_patient(patient.id).is_active)

    def test_controls_retention_uses_separate_clocks(self) -> None:
        from scripts.review_retention import review
        report = review(self.database_path, 30, receipts_days=90, events_days=365)
        self.assertLess(report["cortes_utc"]["eventos"], report["cortes_utc"]["comprovantes"])
        self.assertLess(report["cortes_utc"]["comprovantes"], report["antes_de_utc"])
        self.assertRaises(ValueError, review, self.database_path, 30, receipts_days=0)
        self.assertRaises(ValueError, review, self.database_path, 30, events_days=True)

    def test_l3_retention_reports_only_counts(self) -> None:
        from scripts.review_retention import review
        from app.database import get_connection
        person = self.patient_service.create_patient(full_name="Conta Fictícia", document_id="PR-596",
                                                     birth_date="", phone="", notes="", biometric_sample="teste")
        with get_connection(self.database_path) as db:
            db.execute("UPDATE patients SET created_at = %s, updated_at = %s WHERE id = %s",
                       ("2000-01-01T00:00:00Z", "2000-01-01T00:00:00Z", person.id))
        for invalid in (False, 0, -1, 36501, "30"):
            self.assertRaises(ValueError, review, self.database_path, invalid)
        first = review(self.database_path, 30)
        self.assertEqual(first["cadastros"], 1)
        self.assertEqual(set(first), {"antes_de_utc", "cadastros", "presencas", "comprovantes", "eventos"})
        self.attendance_service.register_attendance(patient_id=person.id, biometric_sample="teste")
        self.assertEqual(review(self.database_path, 30)["cadastros"], 0)
        self.assertEqual(self.attendance_service.count_records(), 1)
        self.assertTrue(self.patient_service.get_patient(person.id).is_active)

    def _l12_patient(self):
        return self.patient_service.create_patient(full_name="Pessoa Teste", document_id="PR-123",
                                                   birth_date="", phone="", notes="", biometric_sample="teste")

    def test_l12_confirmation_single_connection(self):
        from app import database
        patient = self._l12_patient()
        with patch.object(database, "_pool_for", wraps=database._pool_for) as calls:
            self.attendance_service.register_attendance(patient_id=patient.id, biometric_sample="teste")
        self.assertEqual(calls.call_count, 1)

    def test_cis_backup_excludes_concurrent_receipt_writes(self):
        from app.database import get_connection
        patient = self._l12_patient()
        service = self.attendance_service

        def verify_lock(_record_id):
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(1) as pool:
                self.assertFalse(pool.submit(try_backup).result(timeout=5))

        def try_backup():
            with get_connection(self.database_path) as db:
                return db.execute("SELECT pg_try_advisory_xact_lock(842130, 1) AS locked").fetchone()["locked"]

        service.register_attendance(patient_id=patient.id, biometric_sample="teste", on_recorded=verify_lock)
        self.assertTrue(try_backup())
        self.patient_service.remove_patient_from_system(patient.id, on_removed=verify_lock)
        self.assertTrue(try_backup())

    def test_l12_independent_reader_never_sees_partial_record(self):
        from concurrent.futures import ThreadPoolExecutor
        service = self.attendance_service
        patient = self._l12_patient()
        writer = service.receipt_archive.export_receipt
        observed = []

        def check(**kwargs):
            with ThreadPoolExecutor(1) as pool:
                observed.append(pool.submit(service.count_records).result(timeout=6))
            return writer(**kwargs)

        with patch.object(service.receipt_archive, "export_receipt", side_effect=check):
            service.register_attendance(patient_id=patient.id, biometric_sample="teste")
        self.assertEqual(observed, [0])
        self.assertEqual(service.count_records(), 1)

    def test_l12_disk_failure(self):
        service = self.attendance_service
        with patch("os.fsync", side_effect=OSError("volume indisponível")):
            self.assertRaises(RuntimeError, service.register_attendance,
                              patient_id=self._l12_patient().id, biometric_sample="teste")
        self.assertFalse(list(self.exports_dir.rglob("*.brec")))
        self.assertEqual(service.count_records(), 0)

    def test_l12_removal_rollback(self):
        patient = self._l12_patient()
        svc = self.patient_service
        record = self.attendance_service.register_attendance(patient_id=patient.id, biometric_sample="teste")
        with patch.object(svc.attendance_repository, "anonymize_patient_history", side_effect=RuntimeError):
            self.assertRaises(RuntimeError, svc.remove_patient_from_system, patient.id)
        self.assertIn("Pessoa Teste", self.attendance_service.read_receipt(record.exported_file))
        self.assertEqual(svc.get_patient(patient.id).full_name, "Pessoa Teste")

    def test_l12_stage_collision_preserves_both(self):
        patient = self._l12_patient()
        svc = self.attendance_service
        records = [svc.register_attendance(patient_id=patient.id, biometric_sample="teste") for _ in range(2)]
        path = svc.resolve_receipt_path(records[0].exported_file)
        pending = path.with_suffix(".brec.pending-delete")
        pending.write_bytes(b"pendente")
        self.assertRaises(OSError, self.patient_service.remove_patient_from_system, patient.id)
        self.assertEqual(pending.read_bytes(), b"pendente")
        for record in records:
            self.assertIn("Pessoa Teste", svc.read_receipt(record.exported_file))

    def test_l12_receipt_is_bound_to_record(self):
        from dataclasses import replace
        service = self.attendance_service
        patient = self._l12_patient()
        record = service.register_attendance(patient_id=patient.id, biometric_sample="teste")
        self.assertIn("Pessoa Teste", service.read_record_receipt(record))
        self.assertRaises(ReceiptNotFoundError, service.read_record_receipt, replace(record, id=record.id + 1))

    def test_l12_rescan_requires_volume(self):
        from scripts.check_receipts import inspect_archive
        from app.services.attendance_receipts import AttendanceReceiptArchive
        archive = AttendanceReceiptArchive(self.base_path / "vol-ausente")
        self.assertRaises(OSError, inspect_archive, self.database_path, archive)

    def test_l12_migration_preserves_valid_file_on_io_error(self):
        service = self.attendance_service
        record = service.register_attendance(patient_id=self._l12_patient().id, biometric_sample="teste")
        path = service.resolve_receipt_path(record.exported_file)
        original = path.read_bytes()
        with patch("os.fsync", side_effect=OSError):
            self.assertRaises(OSError, service.receipt_archive.normalize_stored_receipt_path, record.exported_file)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_l12_connection_lost_during_confirmation(self):
        from app.database import DatabaseError, get_connection
        service = self.attendance_service
        patient = self._l12_patient()

        def lost(_record_id):
            with get_connection(self.database_path) as db:
                db._connection.close()
                db.execute("SELECT 1")

        self.assertRaises(DatabaseError, service.register_attendance,
                          patient_id=patient.id, biometric_sample="teste", on_recorded=lost)
        self.assertFalse(list(self.exports_dir.rglob("*.brec")))
        self.assertEqual(service.count_records(), 0)
        self.assertEqual(service.register_attendance(patient_id=patient.id, biometric_sample="teste").status, "CONFIRMADO")

    def test_l12_inventory_and_limits(self):
        from scripts.check_receipts import inspect_archive
        service = self.attendance_service
        record = service.register_attendance(patient_id=self._l12_patient().id, biometric_sample="teste")
        path = service.resolve_receipt_path(record.exported_file)
        result = inspect_archive(self.database_path, service.receipt_archive)
        self.assertEqual(result, dict(verified=1, missing=0, unreadable=0, pending=0, orphan=0))
        path.with_suffix(".brec.pending-delete").write_bytes(b"pendente")
        path.with_name("outro.brec").write_bytes(b"orfao")
        path.write_bytes(bytes(262145))
        with patch.object(service.data_protector, "decrypt_file_payload", side_effect=AssertionError):
            self.assertRaises(ReceiptNotFoundError, service.read_receipt, record.exported_file)
        result = inspect_archive(self.database_path, service.receipt_archive)
        self.assertEqual(result, dict(verified=0, missing=0, unreadable=1, pending=1, orphan=1))
        path.unlink()
        self.assertEqual(inspect_archive(self.database_path, service.receipt_archive)["missing"], 1)

    def test_l3_exclusive_receipt(self) -> None:
        archive = self.attendance_service.receipt_archive
        patient = self.patient_service.create_patient(full_name="Pessoa Teste", document_id="PR-123",
                                                      birth_date="", phone="", notes="", biometric_sample="teste")
        args = dict(record_id=111, patient=patient, check_in_at="2026-05-12T15:00:00Z", notes="",
                    biometric_mode="mock", biometric_score=1.0)
        path = archive.export_receipt(**args)
        payload = path.read_bytes()
        self.assertRaises(FileExistsError, archive.export_receipt, **args)
        self.assertEqual(path.read_bytes(), payload)
        args["check_in_at"] = "../invalido"
        self.assertRaises(ValueError, archive.export_receipt, **args)

    def test_register_attendance_generates_receipt(self) -> None:
        """Valida que o registro de presença gera o comprovante."""
        patient = self.patient_service.create_patient(
            full_name="Maria Clara",
            document_id="PRONT-001",
            birth_date="10/11/1982",
            phone="31999999999",
            notes="Paciente de teste",
            biometric_sample="amostra-secreta",
        )

        record = self.attendance_service.register_attendance(
            patient_id=patient.id,
            biometric_sample="amostra-secreta",
            notes="Consulta confirmada",
        )

        self.assertEqual(record.status, "CONFIRMADO")
        self.assertTrue(record.check_in_at.endswith("Z"))
        self.assertFalse(Path(record.exported_file).is_absolute())
        receipt_path = self.attendance_service.resolve_receipt_path(record.exported_file)
        self.assertIsNotNone(receipt_path)
        self.assertTrue(receipt_path.exists())
        encrypted_payload = receipt_path.read_bytes()
        self.assertNotIn(b"Maria Clara", encrypted_payload)
        self.assertNotIn(b"Consulta confirmada", encrypted_payload)
        content = self.attendance_service.read_receipt(record.exported_file)
        self.assertIn("Maria Clara", content)
        self.assertIn("Consulta confirmada", content)

    def test_register_attendance_rejects_invalid_biometric(self) -> None:
        """Valida que o registro de presença rejeita biometria inválida."""
        patient = self.patient_service.create_patient(
            full_name="Joao Pedro",
            document_id="PRONT-002",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="senha-valida",
        )

        with self.assertRaisesRegex(ValueError, "Falha na validação biométrica"):
            self.attendance_service.register_attendance(
                patient_id=patient.id,
                biometric_sample="senha-incorreta",
                notes="",
            )

    def test_mock_biometric_rejects_template_with_weak_iterations(self) -> None:
        """Rejeita template adulterado para reduzir custo PBKDF2."""
        template = self.provider.enroll("senha-valida")
        template.iterations = 1

        verification = self.provider.verify("senha-valida", template)

        self.assertFalse(verification.matched)

    def test_update_patient_keeps_existing_biometric_when_empty(self) -> None:
        """Valida que a atualização do paciente preserva a biometria existente quando a nova amostra está vazia."""
        patient = self.patient_service.create_patient(
            full_name="Ana Luiza",
            document_id="PRONT-003",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="token-fixo",
        )

        updated = self.patient_service.update_patient(
            patient.id,
            full_name="Ana Luiza Santos",
            document_id="PRONT-003",
            birth_date="",
            phone="31988887777",
            notes="Atualizado",
            biometric_sample="",
        )

        self.assertEqual(updated.full_name, "Ana Luiza Santos")
        self.assertTrue(updated.has_biometrics)
        record = self.attendance_service.register_attendance(
            patient_id=updated.id,
            biometric_sample="token-fixo",
            notes="Retorno",
        )
        self.assertEqual(record.patient_name, "Ana Luiza Santos")

    def test_photo_requires_complete_jpeg_and_strips_metadata(self) -> None:
        from tests.photo_helpers import jpeg_url

        normalize = self.patient_service._normalize_photo_data
        self.assertRaises(ValueError, normalize, "data:image/jpeg;base64,/9j/2Q==")
        self.assertRaises(ValueError, normalize, jpeg_url(width=1025))
        self.assertEqual(normalize(jpeg_url(comment=b"origem privada")), PHOTO_DATA_URL)

    def test_photo_rejects_extra_frames_and_trailing_bytes(self) -> None:
        import base64

        prefix, encoded = PHOTO_DATA_URL.split(",")
        raw = base64.b64decode(encoded)
        for extra in (raw, b"extra"):
            combined = prefix + "," + base64.b64encode(raw + extra).decode("ascii")
            self.assertRaises(ValueError, self.patient_service._normalize_photo_data, combined)

    def test_selector_is_minimal_and_patient_page_batches_procedures(self) -> None:
        from unittest.mock import patch

        from app.services import patient_repository as repository

        for i in range(3):
            self.patient_service.create_patient(
                full_name=f"Teste {i}", document_id=f"SELETOR-{i}", birth_date="", phone="", notes="",
                biometric_sample=f"amostra-{i}", procedure_codes=["03.04.01.036-7"], photo_data=PHOTO_DATA_URL,
            )
        with patch.object(repository, "get_connection", wraps=repository.get_connection) as db:
            candidate = self.patient_service.get_attendance_candidate(2)
            self.assertEqual(db.call_count, 1)
            self.assertEqual(candidate.document_id, "SELETOR-1")
            self.assertFalse(hasattr(candidate, "biometric_template"))
            self.assertFalse(hasattr(candidate, "photo_data"))
            db.reset_mock()
            page, total = self.patient_service.page_patients()
            self.assertEqual(total, 3)
            self.assertEqual([p.procedures[0].code for p in page], ["03.04.01.036-7"] * 3)
            self.assertLessEqual(db.call_count, 3)

    def test_acceptance_scope_rechecked_under_lock(self) -> None:
        patient = self.patient_service.create_patient(full_name="Cadastro Teste", document_id="NOVO-001",
                                                      birth_date="", phone="", notes="", biometric_sample="teste")
        self.assertRaises(PermissionError, self.attendance_service.register_attendance, patient_id=patient.id,
                          biometric_sample="teste", viewer_unit_id=45)
        self.assertRaises(PermissionError, self.patient_service.remove_patient_from_system, patient.id, viewer_unit_id=45)
        self.assertTrue(self.patient_service.get_patient(patient.id).is_active)
        self.assertEqual(self.attendance_service.count_records(), 0)

    def test_web_patient_summary_does_not_decrypt_private_blobs(self) -> None:
        from unittest.mock import patch

        service = self.patient_service
        service.create_patient(
            full_name="Teste Foto", document_id="FOTO-10", birth_date="", phone="", notes="",
            biometric_sample="amostra", photo_data=PHOTO_DATA_URL, procedure_codes=["03.04.01.036-7"],
        )
        service.create_patient(full_name="Teste Vazio", document_id="FOTO-11", birth_date="", phone="", notes="", biometric_sample="amostra2")
        with patch.object(service.repository, "_decrypt_field", wraps=service.repository._decrypt_field) as decrypt:
            page, total = service.page_patient_summaries(search="teste", limit=10)
        self.assertEqual(total, 2)
        self.assertEqual([p.full_name for p in page], ["Teste Foto", "Teste Vazio"])
        self.assertEqual([(p.has_biometrics, p.has_photo) for p in page], [(True, True), (True, False)])
        self.assertEqual(page[0].procedures[0].code, "03.04.01.036-7")
        self.assertFalse(hasattr(page[0], "biometric_template"))
        self.assertFalse(hasattr(page[0], "photo_data"))
        self.assertFalse({"biometric_template", "photo_data"} & {c.args[0] for c in decrypt.call_args_list})
        self.assertEqual(service.page_patient_summaries(viewer_unit_id=12), ([], 0))

    def test_patient_photo_is_saved_validated_and_preserved_on_update(self) -> None:
        """Valida foto JPEG no cadastro sem exigir recaptura em atualização."""
        patient = self.patient_service.create_patient(
            full_name="Paciente Foto",
            document_id="PRONT-FOTO-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-foto",
            photo_data=PHOTO_DATA_URL,
        )

        self.assertTrue(patient.has_photo)
        self.assertEqual(patient.photo_data, PHOTO_DATA_URL)

        updated = self.patient_service.update_patient(
            patient.id,
            full_name="Paciente Foto Atualizado",
            document_id="PRONT-FOTO-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="",
            photo_data="",
        )

        self.assertEqual(updated.photo_data, PHOTO_DATA_URL)

        with self.assertRaisesRegex(ValueError, "foto do paciente"):
            self.patient_service.update_patient(
                patient.id,
                full_name="Paciente Foto Atualizado",
                document_id="PRONT-FOTO-01",
                birth_date="",
                phone="",
                notes="",
                biometric_sample="",
                photo_data="data:image/png;base64,/9j/2Q==",
            )

    def test_patient_procedures_are_saved_updated_and_validated(self) -> None:
        """Valida vínculo de procedimentos de radioterapia no cadastro do paciente."""
        catalog = self.patient_service.list_radiotherapy_procedures()
        self.assertEqual(catalog[0].code, "03.04.01.036-7")
        self.assertEqual(catalog[-1].code, "03.04.01.017-0")

        patient = self.patient_service.create_patient(
            full_name="Paciente Radioterapia",
            document_id="PRONT-RADIO-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-radio",
            procedure_codes="03.04.01.036-7,03.04.01.041-3,03.04.01.036-7",
        )

        self.assertEqual(
            [procedure.code for procedure in patient.procedures],
            ["03.04.01.036-7", "03.04.01.041-3"],
        )
        self.assertEqual(patient.procedures[0].name, "RADIOTERAPIA DE CABEÇA E PESCOÇO")

        updated = self.patient_service.update_patient(
            patient.id,
            full_name="Paciente Radioterapia Atualizada",
            document_id="PRONT-RADIO-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="",
            procedure_codes=["03.04.01.045-6"],
        )
        self.assertEqual(
            [procedure.code for procedure in updated.procedures],
            ["03.04.01.045-6"],
        )

        preserved = self.patient_service.update_patient(
            patient.id,
            full_name="Paciente Radioterapia Preservada",
            document_id="PRONT-RADIO-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="",
        )
        self.assertEqual(
            [procedure.code for procedure in preserved.procedures],
            ["03.04.01.045-6"],
        )

        with self.assertRaisesRegex(ValueError, "Procedimento de radioterapia inválido"):
            self.patient_service.create_patient(
                full_name="Paciente Procedimento Inválido",
                document_id="PRONT-RADIO-02",
                birth_date="",
                phone="",
                notes="",
                biometric_sample="bio-radio-invalido",
                procedure_codes="03.04.01.999-9",
            )

    def test_patient_print_fields_are_saved_and_used_in_frequency_sheet(self) -> None:
        """Valida campos do cadastro usados na ficha de frequência."""
        patient = self.patient_service.create_patient(
            full_name="Paciente Campos Impressão",
            document_id="DOC-CAMPOS-FICHA",
            medical_record="PRONT-CAMPOS-FICHA",
            birth_date="10/11/1982",
            phone="",
            notes="",
            biometric_sample="bio-campos-ficha",
            attendance="ATD-123",
            city="Cidade Exemplo",
            district="Bairro Norte",
            state="UF",
            doctor="Dra. Ana Costa",
            bed="Leito 7",
            appointment_datetime="14/05/2026 09:30",
            same_registration="SAME-456",
            cns="898001234567890",
            sex="Feminino",
            marital_status="Solteira",
            apac_number="APAC-789",
            apac_validity="31/12/2026",
        )

        stored = self.patient_service.get_patient(patient.id)
        self.assertEqual(stored.attendance, "ATD-123")
        self.assertEqual(stored.city, "Cidade Exemplo")
        self.assertEqual(stored.district, "Bairro Norte")
        self.assertEqual(stored.state, "UF")
        self.assertEqual(stored.doctor, "Dra. Ana Costa")
        self.assertEqual(stored.bed, "Leito 7")
        self.assertEqual(stored.appointment_datetime, "14/05/2026 09:30")
        self.assertEqual(stored.same_registration, "SAME-456")
        self.assertEqual(stored.cns, "898001234567890")
        self.assertEqual(stored.sex, "Feminino")
        self.assertEqual(stored.marital_status, "Solteira")
        self.assertEqual(stored.apac_number, "APAC-789")
        self.assertEqual(stored.apac_validity, "31/12/2026")

        sheet = FrequencySheetService(
            patient_service=self.patient_service,
            attendance_service=self.attendance_service,
        ).build_for_patient(patient.id)
        patient_fields = dict(sheet.patient_fields)
        identification_fields = dict(sheet.identification_fields)

        self.assertNotIn("Prestador", identification_fields)
        self.assertEqual(sheet.date_time, "14/05/2026 09:30")
        self.assertEqual(patient_fields["Atendimento"], "ATD-123")
        self.assertEqual(patient_fields["Cidade"], "Cidade Exemplo")
        self.assertEqual(patient_fields["Bairro"], "Bairro Norte")
        self.assertEqual(patient_fields["Estado"], "UF")
        self.assertEqual(patient_fields["Médico"], "Dra. Ana Costa")
        self.assertEqual(patient_fields["Leito"], "Leito 7")
        self.assertEqual(patient_fields["Matrícula SAME"], "SAME-456")
        self.assertEqual(patient_fields["CNS"], "898001234567890")
        self.assertEqual(patient_fields["Sexo"], "Feminino")
        self.assertEqual(patient_fields["Estado civil"], "Solteira")
        self.assertEqual(identification_fields["CNS"], "898001234567890")
        self.assertEqual(identification_fields["Validade APAC"], "31/12/2026")
        self.assertEqual(identification_fields["Número da APAC"], "APAC-789")

    def test_patient_name_is_normalized_to_initial_capitals(self) -> None:
        """Valida tratamento de caixa no nome do paciente."""
        patient = self.patient_service.create_patient(
            full_name="  MARIA   CLARA DA SILVA  ",
            document_id="PRONT-NOME-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-nome",
        )

        self.assertEqual(patient.full_name, "Maria Clara Da Silva")

        updated = self.patient_service.update_patient(
            patient.id,
            full_name="JOAO PEDRO",
            document_id="PRONT-NOME-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="",
        )

        self.assertEqual(updated.full_name, "Joao Pedro")

    def test_patient_birth_date_accepts_brazilian_short_year_input(self) -> None:
        """Valida que a data de nascimento do paciente aceita ano abreviado no formato brasileiro."""
        patient = self.patient_service.create_patient(
            full_name="Pedro Alves",
            document_id="PRONT-004",
            birth_date="10/11/82",
            phone="",
            notes="",
            biometric_sample="token-curto",
        )

        self.assertEqual(patient.birth_date, "10/11/1982")

    def test_create_patient_rejects_duplicate_document_id(self) -> None:
        """Valida que a criação de paciente rejeita documento identificador duplicado."""
        original = self.patient_service.create_patient(
            full_name="Paciente Duplicado 1",
            document_id="DOC-1000",
            medical_record="PRONT-1000",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="biometria-duplicada-1",
        )

        with self.assertRaisesRegex(ValueError, "Já existe um paciente cadastrado"):
            self.patient_service.create_patient(
                full_name="Paciente Duplicado 2",
                document_id="DOC-1000",
                medical_record="PRONT-1001",
                birth_date="",
                phone="",
                notes="",
                biometric_sample="biometria-duplicada-2",
            )

        stored = self.patient_service.get_patient(original.id)
        self.assertIsNotNone(stored)
        self.assertEqual(stored.full_name, "Paciente Duplicado 1")
        self.assertEqual(stored.document_id, "DOC-1000")
        self.assertEqual(stored.medical_record, "PRONT-1000")
        self.assertEqual(self.patient_service.count_patients(), 1)

    def test_create_patient_rejects_duplicate_medical_record(self) -> None:
        """Valida que a criação rejeita prontuário duplicado sem sobrescrever o paciente original."""
        original = self.patient_service.create_patient(
            full_name="Paciente Prontuário 1",
            document_id="DOC-1001",
            medical_record="PRONT-2000",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="biometria-prontuario-1",
        )

        with self.assertRaisesRegex(ValueError, "prontuário"):
            self.patient_service.create_patient(
                full_name="Paciente Prontuário 2",
                document_id="DOC-1002",
                medical_record="PRONT-2000",
                birth_date="",
                phone="",
                notes="",
                biometric_sample="biometria-prontuario-2",
            )

        stored = self.patient_service.get_patient(original.id)
        self.assertIsNotNone(stored)
        self.assertEqual(stored.full_name, "Paciente Prontuário 1")
        self.assertEqual(stored.document_id, "DOC-1001")
        self.assertEqual(stored.medical_record, "PRONT-2000")
        self.assertEqual(self.patient_service.count_patients(), 1)

    def test_list_patients_supports_alphabetical_order_search_and_pagination(self) -> None:
        """Valida listagem alfabética, busca por identificador e paginação de pacientes."""
        for index, payload in enumerate(
            [
                ("Bruno Lima", "PRONT-1100"),
                ("Ana Clara", "PRONT-1101"),
                ("Ana Beatriz", "PRONT-1102"),
            ],
            start=1,
        ):
            self.patient_service.create_patient(
                full_name=payload[0],
                document_id=payload[1],
                birth_date="",
                phone="",
                notes="",
                biometric_sample=f"biometria-ordem-{index}",
            )

        first_page = self.patient_service.list_patients(limit=2, offset=0)
        second_page = self.patient_service.list_patients(limit=2, offset=2)
        filtered = self.patient_service.list_patients(search="PRONT-1102", limit=10, offset=0)

        self.assertEqual([item.full_name for item in first_page], ["Ana Beatriz", "Ana Clara"])
        self.assertEqual([item.full_name for item in second_page], ["Bruno Lima"])
        self.assertEqual([item.document_id for item in filtered], ["PRONT-1102"])

    def test_page_patients_searches_identifier_or_name(self) -> None:
        """Valida busca por CPF/documento, prontuário/laudo ou nome."""
        for name, document, medical_record in [
            ("Busca Ana 01", "CPF-2101", "PRONT-2101"),
            ("Busca Ana 02", "CPF-2102", "PRONT-2102"),
            ("Busca Ana 03", "CPF-2103", "PRONT-2103"),
            ("Outro Nome", "CPF-2199", "PRONT-2199"),
        ]:
            self.patient_service.create_patient(
                full_name=name,
                document_id=document,
                medical_record=medical_record,
                birth_date="",
                phone="",
                notes="",
                biometric_sample=f"bio-{document}",
            )

        page, total = self.patient_service.page_patients(search="CPF-2102", limit=2, offset=0)

        self.assertEqual(total, 1)
        self.assertEqual([item.full_name for item in page], ["Busca Ana 02"])

        page, total = self.patient_service.page_patients(search="PRONT-2101", limit=2, offset=0)

        self.assertEqual(total, 1)
        self.assertEqual([item.full_name for item in page], ["Busca Ana 01"])

        page, total = self.patient_service.page_patients(search="Busca Ana", limit=2, offset=0)

        self.assertEqual(total, 3)
        self.assertEqual([item.full_name for item in page], ["Busca Ana 01", "Busca Ana 02"])

    def test_patient_full_listing_uses_alphabetical_order(self) -> None:
        """Valida que a listagem integral segue a ordem alfabética."""

        recent_service = PatientService(
            database_path=self.base_path / "recent_listing.db",
            biometric_provider=self.provider,
            initialize_runtime=True,
        )
        recent_service.create_patient(
            full_name="Paciente Zeta",
            document_id="PRONT-LIM-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-lim-01",
        )
        recent_service.create_patient(
            full_name="Paciente Alfa",
            document_id="PRONT-LIM-02",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-lim-02",
        )

        page, total = recent_service.page_patients(limit=10, offset=0)

        self.assertEqual(total, 2)
        self.assertEqual([item.full_name for item in page], ["Paciente Alfa", "Paciente Zeta"])

    def test_patient_search_uses_identifier_blind_lookup(self) -> None:
        """Valida índice cego para identificadores e fallback por nome."""

        protected_search_service = PatientService(
            database_path=self.base_path / "search_lookup.db",
            biometric_provider=self.provider,
            initialize_runtime=True,
        )
        protected_search_service.create_patient(
            full_name="Paciente Busca Protegida 01",
            document_id="DOC-PROTEGIDO-01",
            medical_record="PRONT-PROTEGIDO-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-protegido-01",
        )
        protected_search_service.create_patient(
            full_name="Paciente Busca Protegida 02",
            document_id="DOC-PROTEGIDO-02",
            medical_record="PRONT-PROTEGIDO-02",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-protegido-02",
        )

        page, total = protected_search_service.page_patients(
            search="DOC-PROTEGIDO-02",
            limit=10,
            offset=0,
        )

        self.assertEqual(total, 1)
        self.assertEqual([item.full_name for item in page], ["Paciente Busca Protegida 02"])

        page, total = protected_search_service.page_patients(
            search="PRONT-PROTEGIDO-01",
            limit=10,
            offset=0,
        )

        self.assertEqual(total, 1)
        self.assertEqual([item.full_name for item in page], ["Paciente Busca Protegida 01"])

        page, total = protected_search_service.page_patients(
            search="Protegida",
            limit=10,
            offset=0,
        )

        self.assertEqual(total, 2)
        self.assertEqual(
            [item.full_name for item in page],
            ["Paciente Busca Protegida 01", "Paciente Busca Protegida 02"],
        )

    def test_document_uniqueness_uses_blind_index(self) -> None:
        """Valida que a unicidade do documento continua protegida pelo índice cego."""

        protected_document_service = PatientService(
            database_path=self.base_path / "document_lookup.db",
            biometric_provider=self.provider,
            initialize_runtime=True,
        )
        protected_document_service.create_patient(
            full_name="Paciente Documento 01",
            document_id="DOC-BLIND-01",
            medical_record="PRONT-DOC-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-doc-01",
        )
        protected_document_service.create_patient(
            full_name="Paciente Documento 02",
            document_id="DOC-BLIND-02",
            medical_record="PRONT-DOC-02",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-doc-02",
        )

        with self.assertRaisesRegex(ValueError, "Já existe um paciente cadastrado"):
            protected_document_service.create_patient(
                full_name="Paciente Documento Duplicado",
                document_id="DOC-BLIND-01",
                medical_record="PRONT-DOC-03",
                birth_date="",
                phone="",
                notes="",
                biometric_sample="bio-doc-03",
            )

        with self.assertRaisesRegex(ValueError, "Já existe um paciente cadastrado"):
            protected_document_service.create_patient(
                full_name="Paciente Documento Duplicado Formatado",
                document_id="DOCBLIND01",
                medical_record="PRONT-DOC-04",
                birth_date="",
                phone="",
                notes="",
                biometric_sample="bio-doc-04",
            )

    def test_medical_record_uniqueness_uses_blind_index(self) -> None:
        """Valida que a unicidade do prontuário usa índice cego separado do documento."""

        protected_document_service = PatientService(
            database_path=self.base_path / "medical_record_lookup.db",
            biometric_provider=self.provider,
            initialize_runtime=True,
        )
        protected_document_service.create_patient(
            full_name="Paciente Prontuário 01",
            document_id="DOC-MR-01",
            medical_record="PRONT-BLIND-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-mr-01",
        )
        protected_document_service.create_patient(
            full_name="Paciente Prontuário 02",
            document_id="DOC-MR-02",
            medical_record="PRONT-BLIND-02",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="bio-mr-02",
        )

        with self.assertRaisesRegex(ValueError, "prontuário"):
            protected_document_service.create_patient(
                full_name="Paciente Prontuário Duplicado",
                document_id="DOC-MR-03",
                medical_record="PRONT-BLIND-01",
                birth_date="",
                phone="",
                notes="",
                biometric_sample="bio-mr-03",
            )

    def test_list_patient_records_filters_by_patient_e_periodo(self) -> None:
        """Valida que a listagem de registros do paciente aplica filtros por paciente e período."""
        paciente = self.patient_service.create_patient(
            full_name="Paciente Histórico",
            document_id="PRONT-1400",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="biometria-historico",
        )
        outro_paciente = self.patient_service.create_patient(
            full_name="Paciente Externo",
            document_id="PRONT-1401",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="biometria-externa",
        )

        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 4, 15, 9, 30),
            notes="Consulta da semana",
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 4, 2, 8, 0),
            notes="Consulta do mês",
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 2, 10, 14, 15),
            notes="Consulta do ano",
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2025, 12, 20, 11, 45),
            notes="Consulta de outro ano",
        )
        self._create_record_with_timestamp(
            patient_id=outro_paciente.id,
            check_in_at=datetime(2026, 4, 15, 10, 0),
            notes="Consulta de terceiro",
        )

        semana = self.attendance_service.list_patient_records(
            patient_id=paciente.id,
            period="week",
            reference="2026-W16",
        )
        mes = self.attendance_service.list_patient_records(
            patient_id=paciente.id,
            period="month",
            reference="2026-04",
        )
        ano = self.attendance_service.list_patient_records(
            patient_id=paciente.id,
            period="year",
            reference="2026",
        )
        completo = self.attendance_service.list_patient_records(patient_id=paciente.id)

        self.assertEqual([item.notes for item in semana], ["Consulta da semana"])
        self.assertEqual([item.notes for item in mes], ["Consulta da semana", "Consulta do mês"])
        self.assertEqual(
            [item.notes for item in ano],
            ["Consulta da semana", "Consulta do mês", "Consulta do ano"],
        )
        self.assertEqual(
            [item.notes for item in completo],
            ["Consulta da semana", "Consulta do mês", "Consulta do ano", "Consulta de outro ano"],
        )

    def test_frequency_sheet_consolidates_full_treatment_chronologically(self) -> None:
        """Valida a ficha de frequência do tratamento completo."""
        paciente = self.patient_service.create_patient(
            full_name="Paciente Ficha",
            document_id="DOC-FICHA",
            medical_record="PRONT-FICHA",
            birth_date="10/11/1982",
            phone="",
            notes="",
            biometric_sample="biometria-ficha",
            procedure_codes=["03.04.01.036-7"],
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 4, 2, 8, 0),
            notes="Segundo comparecimento",
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 2, 10, 14, 15),
            notes="Primeiro comparecimento",
        )

        sheet = FrequencySheetService(
            patient_service=self.patient_service,
            attendance_service=self.attendance_service,
        ).build_for_patient(paciente.id)

        self.assertEqual(sheet.authorization_patient_name, "Paciente Ficha")
        self.assertEqual([row.date for row in sheet.attendance_rows], ["10/02/2026", "02/04/2026"])
        self.assertEqual([row.entry_time for row in sheet.attendance_rows], ["14:15", "08:00"])
        self.assertTrue(sheet.attendance_rows[0].entry_record_id.isdigit())
        self.assertEqual(sheet.attendance_rows[0].exit_time, "")
        self.assertEqual(sheet.attendance_rows[0].exit_record_id, "")
        self.assertIn("03.04.01.036-7", sheet.attendance_rows[0].procedure)

    def test_frequency_sheet_pairs_entry_and_exit_records(self) -> None:
        """Valida que entrada e saida do mesmo dia aparecem na mesma linha."""
        paciente = self.patient_service.create_patient(
            full_name="Paciente Entrada Saida",
            document_id="DOC-ENTRADA-SAIDA",
            medical_record="PRONT-ENTRADA-SAIDA",
            birth_date="10/11/1982",
            phone="",
            notes="",
            biometric_sample="biometria-entrada-saida",
            procedure_codes=["03.04.01.036-7"],
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 4, 2, 8, 0),
            status="ENTRADA",
            notes="Entrada 01",
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 4, 2, 8, 48),
            status="SAIDA",
            notes="Saida 01",
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 5, 3, 9, 10),
            status="ENTRADA",
            notes="Entrada 02",
        )
        self._create_record_with_timestamp(
            patient_id=paciente.id,
            check_in_at=datetime(2026, 5, 3, 10, 0),
            status="SAIDA",
            notes="Saida 02",
        )

        sheet = FrequencySheetService(
            patient_service=self.patient_service,
            attendance_service=self.attendance_service,
        ).build_for_patient(paciente.id)

        self.assertEqual([row.date for row in sheet.attendance_rows], ["02/04/2026", "03/05/2026"])
        self.assertEqual([row.entry_time for row in sheet.attendance_rows], ["08:00", "09:10"])
        self.assertEqual([row.exit_time for row in sheet.attendance_rows], ["08:48", "10:00"])
        self.assertTrue(sheet.attendance_rows[0].entry_record_id.isdigit())
        self.assertTrue(sheet.attendance_rows[0].exit_record_id.isdigit())
        self.assertNotEqual(sheet.attendance_rows[0].entry_record_id, sheet.attendance_rows[0].exit_record_id)
        self.assertIn("Entrada 01", sheet.attendance_rows[0].observation)
        self.assertIn("Saida 01", sheet.attendance_rows[0].observation)

    def test_page_patient_records_returns_slice_and_total(self) -> None:
        """Valida que a página de histórico devolve o recorte correto e o total correspondente."""
        paciente = self.patient_service.create_patient(
            full_name="Paciente Histórico Páginado",
            document_id="PRONT-1402",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="biometria-historico-paginado",
        )
        for index in range(DEFAULT_PAGE_SIZE + 2):
            self._create_record_with_timestamp(
                patient_id=paciente.id,
                check_in_at=datetime(2026, 4, 15, 9, 30) - timedelta(minutes=index),
                notes=f"Consulta {index:02d}",
            )

        page, total = self.attendance_service.page_patient_records(
            patient_id=paciente.id,
            limit=DEFAULT_PAGE_SIZE,
            offset=DEFAULT_PAGE_SIZE,
        )

        self.assertEqual(total, DEFAULT_PAGE_SIZE + 2)
        self.assertEqual([item.notes for item in page], ["Consulta 50", "Consulta 51"])

    def test_register_attendance_rejects_missing_biometric_sample(self) -> None:
        """Valida que o registro de presença rejeita amostra biométrica ausente."""
        patient = self.patient_service.create_patient(
            full_name="Paciente Sem Amostra",
            document_id="PRONT-1200",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="biometria-obrigatoria",
        )

        with self.assertRaisesRegex(ValueError, "Informe a amostra biométrica"):
            self.attendance_service.register_attendance(
                patient_id=patient.id,
                biometric_sample="",
                notes="",
            )

    def test_register_attendance_rejects_notes_over_limit(self) -> None:
        """Valida que o registro de presença rejeita observações acima do limite."""
        patient = self.patient_service.create_patient(
            full_name="Paciente Observação",
            document_id="PRONT-1300",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="biometria-observacao",
        )

        with self.assertRaisesRegex(ValueError, "As observações excedem o limite permitido"):
            self.attendance_service.register_attendance(
                patient_id=patient.id,
                biometric_sample="biometria-observacao",
                notes="x" * (MAX_NOTES_LENGTH + 1),
            )

    def test_read_receipt_rejects_corrupted_payload(self) -> None:
        """Valida que a leitura do comprovante rejeita conteúdo corrompido de forma segura."""
        patient = self.patient_service.create_patient(
            full_name="Paciente Corrompido",
            document_id="PRONT-1500",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="biometria-corrompida",
        )

        record = self.attendance_service.register_attendance(
            patient_id=patient.id,
            biometric_sample="biometria-corrompida",
            notes="Registro com recibo corrompido",
        )
        receipt_path = self.attendance_service.resolve_receipt_path(record.exported_file)
        self.assertIsNotNone(receipt_path)
        receipt_path.write_bytes(b"enc:v2:dpapi:user\nAAAA")

        with self.assertRaisesRegex(ReceiptNotFoundError, "indisponivel para leitura segura"):
            self.attendance_service.read_receipt(record.exported_file)

    def test_receipt_storage_rejects_path_outside_exports_dir(self) -> None:
        """B-04: caminho fora de exports_dir não vira fallback silencioso por nome."""
        outside_path = self.base_path / "presenca_fora.brec"

        with self.assertRaisesRegex(ReceiptNotFoundError, "fora da pasta de exportação"):
            self.attendance_service.receipt_archive.to_stored_receipt_path(outside_path)

    def test_receipt_fallback_protection_works_without_dpapi(self) -> None:
        """Valida a proteção do comprovante quando o DPAPI não está disponível."""
        fallback_database = self.base_path / "fallback.db"
        fallback_exports = self.base_path / "fallback_exports"
        fallback_protector = DataProtector(
            enabled=False,
            secret_key="fallback-secret-key",
        )
        fallback_patient_service = PatientService(
            database_path=fallback_database,
            exports_dir=fallback_exports,
            biometric_provider=self.provider,
            data_protector=fallback_protector,
            initialize_runtime=True,
        )
        fallback_attendance_service = AttendanceService(
            database_path=fallback_database,
            exports_dir=fallback_exports,
            biometric_provider=self.provider,
            data_protector=fallback_protector,
            initialize_runtime=True,
        )

        patient = fallback_patient_service.create_patient(
            full_name="Paciente Fallback",
            document_id="PRONT-FALLBACK-01",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="biometria-fallback",
        )
        record = fallback_attendance_service.register_attendance(
            patient_id=patient.id,
            biometric_sample="biometria-fallback",
            notes="Recibo protegido sem DPAPI",
        )

        receipt_path = fallback_attendance_service.resolve_receipt_path(record.exported_file)
        self.assertIsNotNone(receipt_path)
        payload = receipt_path.read_bytes()
        self.assertTrue(payload.startswith(DataProtector.FILE_MARKER))
        self.assertNotIn(b"Paciente Fallback", payload)
        self.assertNotIn(b"Recibo protegido sem DPAPI", payload)
        self.assertIn(
            "Paciente Fallback",
            fallback_attendance_service.read_receipt(record.exported_file),
        )

        receipt_path.write_bytes(b"enc:v2:dpapi:user\nAAAA")
        with self.assertRaisesRegex(ReceiptNotFoundError, "indisponivel para leitura segura"):
            fallback_attendance_service.read_receipt(record.exported_file)

    def test_register_attendance_rolls_back_when_receipt_export_fails(self) -> None:
        """Valida que o registro de presença faz rollback quando a exportação do comprovante falha."""
        patient = self.patient_service.create_patient(
            full_name="Paciente Rollback",
            document_id="PRONT-1501",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="biometria-rollback",
        )

        with patch.object(
            self.attendance_service.receipt_archive,
            "export_receipt",
            side_effect=OSError("falha simulada na exportacao"),
        ):
            with self.assertRaisesRegex(RuntimeError, "Não foi possível gerar o comprovante"):
                self.attendance_service.register_attendance(
                    patient_id=patient.id,
                    biometric_sample="biometria-rollback",
                    notes="Registro que deve sofrer rollback",
                )

        self.assertEqual(self.attendance_service.count_records(), 0)
        self.assertEqual(list(self.exports_dir.rglob("*.*")), [])

    def test_remove_patient_from_system_anonymizes_operational_data_and_preserves_history(self) -> None:
        """Valida que a remoção segura anonimiza o paciente, preserva o histórico e inutiliza comprovantes."""

        patient = self.patient_service.create_patient(
            full_name="Paciente Remoção",
            document_id="PRONT-REMOVE-01",
            birth_date="10/11/1982",
            phone="31999990000",
            notes="Paciente para remoção segura.",
            biometric_sample="biometria-remocao",
            photo_data=PHOTO_DATA_URL,
        )
        record = self.attendance_service.register_attendance(
            patient_id=patient.id,
            biometric_sample="biometria-remocao",
            notes="Atendimento que precisa ser preservado sem PII.",
        )
        receipt_path = self.attendance_service.resolve_receipt_path(record.exported_file)
        self.assertIsNotNone(receipt_path)
        self.assertTrue(receipt_path.exists())

        removed = self.patient_service.remove_patient_from_system(patient.id)

        self.assertFalse(removed.is_active)
        self.assertTrue((removed.anonymized_at or "").endswith("Z"))
        self.assertIn("Paciente removido", removed.full_name)
        self.assertEqual(removed.birth_date, "")
        self.assertEqual(removed.phone, "")
        self.assertEqual(removed.notes, "")
        self.assertEqual(removed.biometric_template, "")
        self.assertEqual(removed.photo_data, "")
        self.assertEqual(self.patient_service.list_patients(limit=10, offset=0), [])

        preserved_record = self.attendance_service.get_record(record.id)
        self.assertIsNotNone(preserved_record)
        self.assertIn("Paciente removido", preserved_record.patient_name)
        self.assertEqual(preserved_record.notes, "")
        self.assertEqual(preserved_record.exported_file, "")
        self.assertFalse(receipt_path.exists())

        with self.assertRaisesRegex(ValueError, "foi removido do fluxo operacional"):
            self.attendance_service.register_attendance(
                patient_id=patient.id,
                biometric_sample="biometria-remocao",
                notes="Não deve registrar nova presença.",
            )

        with self.assertRaisesRegex(ValueError, "já foi removido do fluxo operacional"):
            self.patient_service.update_patient(
                patient.id,
                full_name="Tentativa Indevida",
                document_id="PRONT-REMOVE-01",
                birth_date="",
                phone="",
                notes="",
                biometric_sample="",
            )


if __name__ == "__main__":
    unittest.main()
