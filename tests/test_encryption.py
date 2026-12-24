from __future__ import annotations

import os
import shutil
import unittest
from datetime import datetime
from pathlib import Path

from app.database import get_connection, init_database
from app.services.attendance_service import AttendanceService
from app.services.auth_common import _as_timestamp
from app.services.biometric import BiometricTemplate
from app.services.biometric import MockBiometricProvider
from app.services.data_protection import DataProtector
from app.services.patient_service import PatientService
from tests.postgres_helpers import drop_test_schema, require_postgres_url

PHOTO_DATA_URL = "data:image/jpeg;base64,/9j/2Q=="


@unittest.skipUnless(os.name == "nt", "DPAPI somente no Windows")
class EncryptionAtRestTests(unittest.TestCase):
    """Agrupa testes automatizados de encryption at rest."""
    def setUp(self) -> None:
        """Prepara o ambiente isolado necessário para cada teste."""
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        self.base_path = temp_root / f"encryption_{self._testMethodName}"
        if self.base_path.exists():
            shutil.rmtree(self.base_path, ignore_errors=True)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.database_path = self.base_path / "test.db"
        self.exports_dir = self.base_path / "exports"
        self.provider = MockBiometricProvider()
        require_postgres_url()

    def tearDown(self) -> None:
        """Remove os artefatos temporários gerados durante o teste."""
        drop_test_schema(self.database_path)
        shutil.rmtree(self.base_path, ignore_errors=True)

    def test_sensitive_values_are_ciphered_in_postgres_and_receipts(self) -> None:
        """Valida que valores sensíveis ficam cifrados no PostgreSQL e nos comprovantes."""
        patient_service = PatientService(
            database_path=self.database_path,
            biometric_provider=self.provider,
            initialize_runtime=True,
        )
        attendance_service = AttendanceService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
            initialize_runtime=True,
        )

        patient = patient_service.create_patient(
            full_name="Maria Clara",
            document_id="DOC-700",
            medical_record="PRONT-700",
            birth_date="10/11/1982",
            phone="31999999999",
            notes="Paciente oncológica",
            biometric_sample="biometria-secreta",
            photo_data=PHOTO_DATA_URL,
            attendance="ATD-700",
            city="Cidade Exemplo",
            district="Bairro Norte",
            state="UF",
            doctor="Dra. Protegida",
            bed="Leito 7",
            appointment_datetime="14/05/2026 09:30",
            same_registration="SAME-700",
            cns="898001234567890",
            sex="Feminino",
            marital_status="Solteira",
            apac_number="APAC-700",
            apac_validity="31/12/2026",
        )
        record = attendance_service.register_attendance(
            patient_id=patient.id,
            biometric_sample="biometria-secreta",
            notes="Consulta confirmada",
        )

        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                """
                SELECT full_name, document_id, medical_record, attendance, city,
                       district, state, doctor, bed, appointment_datetime,
                       same_registration, cns, sex, marital_status, apac_number,
                       apac_validity, birth_date, phone, notes,
                       biometric_template, photo_data
                FROM patients
                WHERE id = %s
                """,
                (patient.id,),
            ).fetchone()
            record_row = connection.execute(
                """
                SELECT notes, exported_file
                FROM attendance_records
                WHERE id = %s
                """,
                (record.id,),
            ).fetchone()

        for value in row.values():
            self.assertTrue(value.startswith(DataProtector.TEXT_MARKER))
        for value in record_row.values():
            self.assertTrue(value.startswith(DataProtector.TEXT_MARKER))

        self.assertFalse(Path(record.exported_file).is_absolute())
        receipt_path = attendance_service.resolve_receipt_path(record.exported_file)
        self.assertIsNotNone(receipt_path)
        payload = receipt_path.read_bytes()
        self.assertTrue(payload.startswith(DataProtector.FILE_MARKER))
        self.assertNotIn(b"Maria Clara", payload)
        self.assertNotIn(b"Consulta confirmada", payload)
        self.assertIn("Maria Clara", attendance_service.read_receipt(record.exported_file))

    def test_plaintext_legacy_rows_are_migrated_and_purged(self) -> None:
        """Valida a migração e a remoção lógica de linhas legadas em texto puro."""
        init_database(database_path=self.database_path)
        legacy_receipt = self.exports_dir / "2026-04-01" / "presenca_00000001.txt"
        legacy_receipt.parent.mkdir(parents=True, exist_ok=True)
        legacy_receipt.write_text(
            "Paciente: Joao Legado\nObservacoes: Consulta legada\n",
            encoding="utf-8",
        )
        template_json = self.provider.enroll("token-legado").to_json()

        with get_connection(database_path=self.database_path) as connection:
            connection.execute(
                """
                INSERT INTO patients (
                    full_name,
                    document_id,
                    birth_date,
                    phone,
                    notes,
                    biometric_template,
                    created_at,
                    updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    "Joao Legado",
                    "PRONT-LEGADO",
                    "01/01/1980",
                    "31911112222",
                    "Paciente legado em claro",
                    template_json,
                    "2026-04-01 08:00:00",
                    "2026-04-01 08:00:00",
                ),
            )
            connection.execute(
                """
                INSERT INTO attendance_records (
                    patient_id,
                    check_in_at,
                    biometric_score,
                    biometric_mode,
                    status,
                    exported_file,
                    notes
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    1,
                    "2026-04-01 09:00:00",
                    0.99,
                    "mock",
                    "CONFIRMADO",
                    str(legacy_receipt),
                    "Consulta legada",
                ),
            )
            connection.commit()

        patient_service = PatientService(
            database_path=self.database_path,
            biometric_provider=self.provider,
            initialize_runtime=True,
        )
        attendance_service = AttendanceService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
            initialize_runtime=True,
        )

        migrated_patient = patient_service.get_patient(1)
        migrated_record = attendance_service.get_record(1)
        self.assertEqual(migrated_patient.full_name, "Joao Legado")
        self.assertEqual(migrated_record.notes, "Consulta legada")
        self.assertEqual(migrated_patient.created_at, _as_timestamp(datetime(2026, 4, 1, 8, 0)))
        self.assertEqual(migrated_patient.updated_at, _as_timestamp(datetime(2026, 4, 1, 8, 0)))
        self.assertEqual(migrated_record.check_in_at, _as_timestamp(datetime(2026, 4, 1, 9, 0)))
        self.assertTrue(
            BiometricTemplate.from_json(migrated_patient.biometric_template).enrolled_at.endswith("Z")
        )
        self.assertTrue(migrated_record.exported_file.endswith(".brec"))
        self.assertFalse(Path(migrated_record.exported_file).is_absolute())
        self.assertFalse(legacy_receipt.exists())

        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                "SELECT full_name, notes FROM patients WHERE id = 1"
            ).fetchone()
            record_row = connection.execute(
                "SELECT exported_file, notes FROM attendance_records WHERE id = 1"
            ).fetchone()

        for value in row.values():
            self.assertTrue(value.startswith(DataProtector.TEXT_MARKER))
        for value in record_row.values():
            self.assertTrue(value.startswith(DataProtector.TEXT_MARKER))

        migrated_receipt_path = attendance_service.resolve_receipt_path(migrated_record.exported_file)
        self.assertIsNotNone(migrated_receipt_path)
        encrypted_receipt = migrated_receipt_path.read_bytes()
        self.assertTrue(encrypted_receipt.startswith(DataProtector.FILE_MARKER))
        self.assertNotIn(b"Joao Legado", encrypted_receipt)
        self.assertNotIn(b"Consulta legada", encrypted_receipt)

    def test_machine_scope_is_migrated_to_user_scope(self) -> None:
        """Valida a migração do escopo de máquina para o escopo de usuário."""
        machine_protector = DataProtector(scope="machine")
        patient_service_machine = PatientService(
            database_path=self.database_path,
            biometric_provider=self.provider,
            data_protector=machine_protector,
            initialize_runtime=True,
        )
        attendance_service_machine = AttendanceService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
            data_protector=machine_protector,
            initialize_runtime=True,
        )

        patient = patient_service_machine.create_patient(
            full_name="Migração Scope",
            document_id="PRONT-SCOPE",
            birth_date="02/02/1990",
            phone="31912341234",
            notes="Scope machine",
            biometric_sample="scope-machine-token",
        )
        record = attendance_service_machine.register_attendance(
            patient_id=patient.id,
            biometric_sample="scope-machine-token",
            notes="Registro em escopo machine",
        )

        with get_connection(database_path=self.database_path) as connection:
            before_row = connection.execute(
                "SELECT full_name FROM patients WHERE id = %s",
                (patient.id,),
            ).fetchone()
        before_receipt_path = attendance_service_machine.resolve_receipt_path(record.exported_file)
        self.assertIsNotNone(before_receipt_path)
        before_receipt = before_receipt_path.read_bytes()

        user_protector = DataProtector(scope="user")
        patient_service_user = PatientService(
            database_path=self.database_path,
            biometric_provider=self.provider,
            data_protector=user_protector,
            initialize_runtime=True,
        )
        attendance_service_user = AttendanceService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
            data_protector=user_protector,
            initialize_runtime=True,
        )

        migrated_patient = patient_service_user.get_patient(patient.id)
        migrated_record = attendance_service_user.get_record(record.id)
        self.assertEqual(migrated_patient.full_name, "Migração Scope")
        self.assertIn(
            "Registro em escopo machine",
            attendance_service_user.read_receipt(migrated_record.exported_file),
        )

        with get_connection(database_path=self.database_path) as connection:
            after_row = connection.execute(
                "SELECT full_name FROM patients WHERE id = %s",
                (patient.id,),
            ).fetchone()
        after_receipt_path = attendance_service_user.resolve_receipt_path(migrated_record.exported_file)
        self.assertIsNotNone(after_receipt_path)
        after_receipt = after_receipt_path.read_bytes()

        self.assertNotEqual(before_row["full_name"], after_row["full_name"])
        self.assertNotEqual(before_receipt, after_receipt)

    def test_brand_context_is_migrated_to_stable_crypto_context(self) -> None:
        """Valida a migração do contexto de marca para um contexto criptográfico estável."""
        branded_protector = DataProtector(
            context_label="contexto-de-teste.anterior",
            legacy_context_labels=(),
        )
        patient_service_branded = PatientService(
            database_path=self.database_path,
            biometric_provider=self.provider,
            data_protector=branded_protector,
            initialize_runtime=True,
        )
        attendance_service_branded = AttendanceService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
            data_protector=branded_protector,
            initialize_runtime=True,
        )

        patient = patient_service_branded.create_patient(
            full_name="Migração Branding",
            document_id="PRONT-BRAND",
            birth_date="03/03/1991",
            phone="31900001111",
            notes="Contexto atrelado a branding",
            biometric_sample="branding-token",
        )
        record = attendance_service_branded.register_attendance(
            patient_id=patient.id,
            biometric_sample="branding-token",
            notes="Registro com contexto legado",
        )

        with get_connection(database_path=self.database_path) as connection:
            before_row = connection.execute(
                "SELECT full_name FROM patients WHERE id = %s",
                (patient.id,),
            ).fetchone()
        before_receipt_path = attendance_service_branded.resolve_receipt_path(record.exported_file)
        self.assertIsNotNone(before_receipt_path)
        before_receipt = before_receipt_path.read_bytes()

        stable_protector = DataProtector(
            context_label="presenca-clinica.data.v1",
            legacy_context_labels=("contexto-de-teste.anterior",),
        )
        patient_service_stable = PatientService(
            database_path=self.database_path,
            biometric_provider=self.provider,
            data_protector=stable_protector,
            initialize_runtime=True,
        )
        attendance_service_stable = AttendanceService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
            data_protector=stable_protector,
            initialize_runtime=True,
        )

        migrated_patient = patient_service_stable.get_patient(patient.id)
        migrated_record = attendance_service_stable.get_record(record.id)
        self.assertEqual(migrated_patient.full_name, "Migração Branding")
        self.assertIn(
            "Registro com contexto legado",
            attendance_service_stable.read_receipt(migrated_record.exported_file),
        )

        with get_connection(database_path=self.database_path) as connection:
            after_row = connection.execute(
                "SELECT full_name FROM patients WHERE id = %s",
                (patient.id,),
            ).fetchone()
        after_receipt_path = attendance_service_stable.resolve_receipt_path(migrated_record.exported_file)
        self.assertIsNotNone(after_receipt_path)
        after_receipt = after_receipt_path.read_bytes()

        self.assertNotEqual(before_row["full_name"], after_row["full_name"])
        self.assertNotEqual(before_receipt, after_receipt)


class SoftwareEnvelopeAesGcmTests(unittest.TestCase):
    """Testes do envelope de software AES-256-GCM (M-01).

    Independentes de DPAPI — rodam em qualquer plataforma.
    """

    _ARGS = dict(
        purpose="patient.full_name",
        scope="user",
        context_label="presenca-clinica.data.v1",
        secret_key="chave-de-teste-segura",
    )

    def test_new_encryption_produces_v2_blob(self) -> None:
        """Valida que protect_with_software_envelope emite blobs com marcador v2."""
        from app.services.data_protection_envelope import (
            _MARKER_V2,
            protect_with_software_envelope,
        )
        blob = protect_with_software_envelope(b"dado sensivel", **self._ARGS)
        self.assertTrue(blob.startswith(_MARKER_V2), "blob deve iniciar com marcador v2")

    def test_v2_round_trip_decrypts_correctly(self) -> None:
        """Valida que um blob v2 pode ser decifrado e retorna o dado original."""
        from app.services.data_protection_envelope import (
            protect_with_software_envelope,
            unprotect_with_software_envelope,
        )
        plaintext = b"dado muito secreto com caracteres especiais \x00\xff"
        blob = protect_with_software_envelope(plaintext, **self._ARGS)
        recovered = unprotect_with_software_envelope(blob, **self._ARGS)
        self.assertEqual(recovered, plaintext)

    def test_v2_two_encryptions_produce_different_blobs(self) -> None:
        """Valida que nonces aleatórios fazem cada cifração ser única (IV nunca reutilizado)."""
        from app.services.data_protection_envelope import protect_with_software_envelope
        blob1 = protect_with_software_envelope(b"mesmo dado", **self._ARGS)
        blob2 = protect_with_software_envelope(b"mesmo dado", **self._ARGS)
        self.assertNotEqual(blob1, blob2, "blobs de mesma entrada devem diferir por nonce")

    def test_v2_wrong_context_fails_decryption(self) -> None:
        """Valida que um blob v2 não pode ser decifrado com contexto diferente (AAD)."""
        from app.services.data_protection_envelope import (
            protect_with_software_envelope,
            unprotect_with_software_envelope,
        )
        blob = protect_with_software_envelope(b"dado vinculado ao contexto", **self._ARGS)
        wrong_args = dict(self._ARGS, context_label="contexto-errado")
        with self.assertRaises(ValueError):
            unprotect_with_software_envelope(blob, **wrong_args)

    def test_v2_tampered_blob_fails_decryption(self) -> None:
        """Valida que um blob v2 com tag adulterada levanta ValueError."""
        from app.services.data_protection_envelope import (
            protect_with_software_envelope,
            unprotect_with_software_envelope,
        )
        blob = protect_with_software_envelope(b"dado integro", **self._ARGS)
        tampered = bytearray(blob)
        tampered[-1] ^= 0xFF  # inverte último byte (que faz parte da tag GCM)
        with self.assertRaises(ValueError):
            unprotect_with_software_envelope(bytes(tampered), **self._ARGS)

    def test_v2_truncated_blob_fails_decryption(self) -> None:
        """Valida que um blob v2 truncado levanta ValueError (sem panic)."""
        from app.services.data_protection_envelope import (
            protect_with_software_envelope,
            unprotect_with_software_envelope,
        )
        blob = protect_with_software_envelope(b"dado", **self._ARGS)
        with self.assertRaises(ValueError):
            unprotect_with_software_envelope(blob[:15], **self._ARGS)

    def test_legacy_v1_blob_is_still_decryptable(self) -> None:
        """Valida retrocompatibilidade: blobs v1 gerados pelo código antigo ainda decifram."""
        # Gera um blob v1 manualmente usando a função legada interna.
        from app.services.data_protection_envelope import (
            _MARKER_V1,
            _derive_v1_keys,
            _xor_keystream,
            unprotect_with_software_envelope,
        )
        import hashlib
        import hmac as hmac_mod
        import os as os_mod
        # Replicar protect_with_software_envelope versão v1.
        nonce = os_mod.urandom(16)
        enc_key, auth_key = _derive_v1_keys(**self._ARGS)
        plaintext = b"dado legado v1"
        ciphertext = _xor_keystream(plaintext, key=enc_key, nonce=nonce)
        tag = hmac_mod.new(auth_key, nonce + ciphertext, hashlib.sha256).digest()
        v1_blob = _MARKER_V1 + nonce + tag + ciphertext
        # Verificar que unprotect_with_software_envelope aceita e decifra corretamente.
        recovered = unprotect_with_software_envelope(v1_blob, **self._ARGS)
        self.assertEqual(recovered, plaintext)

    def test_envelope_requires_non_empty_secret_key(self) -> None:
        """Valida que chave vazia levanta RuntimeError em vez de usar fallback."""
        from app.services.data_protection_envelope import protect_with_software_envelope
        with self.assertRaises(RuntimeError):
            protect_with_software_envelope(
                b"dado",
                purpose="test",
                scope="user",
                context_label="ctx",
                secret_key="",
            )


class TextEncryptionSoftwareBackendTests(unittest.TestCase):
    """Testes do backend de software (AES-256-GCM) para CAMPOS DE TEXTO.

    Este é o backend que protege PII no banco quando o DPAPI não existe
    (deploy Linux/Docker). Independem de DPAPI e de banco — rodam em
    qualquer plataforma, inclusive no CI Ubuntu.
    """

    SECRET = "chave-de-teste-segura"

    def _software_protector(self, **overrides: object) -> DataProtector:
        """Cria um DataProtector com backend de software explícito."""
        kwargs: dict = dict(
            enabled=True,
            backend="software",
            secret_key=self.SECRET,
        )
        kwargs.update(overrides)
        return DataProtector(**kwargs)

    def test_software_backend_encrypts_text_with_software_marker(self) -> None:
        """Valida que o backend de software cifra texto com o marcador próprio (enc:v2:sw:)."""
        protector = self._software_protector()
        ciphered = protector.encrypt_text("Maria Sigilosa", purpose="patient.full_name")
        self.assertIsNotNone(ciphered)
        self.assertTrue(ciphered.startswith(DataProtector.SOFTWARE_TEXT_MARKER))
        self.assertNotIn("Maria", ciphered)

    def test_software_backend_round_trip_recovers_original_text(self) -> None:
        """Valida que texto cifrado pelo backend de software volta ao original na leitura."""
        protector = self._software_protector()
        original = "Paciente oncológica — çãõ àé 💉"
        ciphered = protector.encrypt_text(original, purpose="patient.notes")
        self.assertEqual(
            protector.decrypt_text(ciphered, purpose="patient.notes"),
            original,
        )

    def test_software_backend_marks_value_as_encrypted(self) -> None:
        """Valida que is_encrypted_text reconhece o marcador do backend de software."""
        protector = self._software_protector()
        ciphered = protector.encrypt_text("dado", purpose="patient.full_name")
        self.assertTrue(DataProtector.is_encrypted_text(ciphered))

    def test_software_backend_works_without_dpapi(self) -> None:
        """Simula uma plataforma sem DPAPI (Linux) e valida o ciclo completo de texto."""
        from unittest.mock import patch

        with patch("app.services.data_protection.windll", None):
            protector = self._software_protector()
            ciphered = protector.encrypt_text("CPF-123", purpose="patient.document_id")
            self.assertTrue(ciphered.startswith(DataProtector.SOFTWARE_TEXT_MARKER))
            self.assertEqual(
                protector.decrypt_text(ciphered, purpose="patient.document_id"),
                "CPF-123",
            )

    def test_auto_backend_selects_software_when_dpapi_unavailable(self) -> None:
        """Valida que backend='auto' resolve para software quando não há DPAPI na plataforma."""
        from unittest.mock import patch

        with patch("app.services.data_protection.windll", None):
            protector = DataProtector(
                enabled=True,
                backend="auto",
                secret_key=self.SECRET,
            )
            self.assertEqual(protector.backend, "software")

    def test_explicit_dpapi_backend_without_dpapi_is_rejected(self) -> None:
        """Valida que backend='dpapi' explícito sem DPAPI disponível recusa construir."""
        from unittest.mock import patch
        from app.services.data_protection import DataProtectionError

        with patch("app.services.data_protection.windll", None):
            with self.assertRaisesRegex(DataProtectionError, "DPAPI"):
                DataProtector(
                    enabled=True,
                    backend="dpapi",
                    secret_key=self.SECRET,
                )

    def test_dpapi_blob_without_dpapi_raises_clear_error(self) -> None:
        """Valida que ler blob DPAPI sem DPAPI levanta DataProtectionError claro.

        Cenário real: dump do Windows restaurado em Linux. Antes desta correção o
        payload cru vazava e estourava UnicodeDecodeError em qualquer leitura.
        """
        import base64
        from unittest.mock import patch
        from app.services.data_protection import DataProtectionError

        dpapi_value = (
            DataProtector.TEXT_MARKER
            + "user:"
            + base64.urlsafe_b64encode(b"blob-dpapi-ilegivel").decode("ascii")
        )
        with patch("app.services.data_protection.windll", None):
            protector = self._software_protector()
            with self.assertRaisesRegex(DataProtectionError, "DPAPI"):
                protector.decrypt_text(dpapi_value, purpose="patient.full_name")

    def test_decrypt_reads_software_blob_even_when_encryption_disabled(self) -> None:
        """Valida leitura tolerante: valores já cifrados decifram mesmo com a cifra desligada.

        Garante que um restore com APP_ENCRYPT_DATA_AT_REST=false não quebra a
        leitura de dados cifrados anteriormente pelo backend de software.
        """
        writer = self._software_protector()
        ciphered = writer.encrypt_text("valor persistido", purpose="patient.notes")
        reader = DataProtector(enabled=False, secret_key=self.SECRET)
        self.assertEqual(
            reader.decrypt_text(ciphered, purpose="patient.notes"),
            "valor persistido",
        )

    def test_wrong_secret_key_fails_text_decryption(self) -> None:
        """Valida que texto do backend de software não decifra com outra APP_SECRET_KEY."""
        from app.services.data_protection import DataProtectionError

        writer = self._software_protector()
        ciphered = writer.encrypt_text("dado protegido", purpose="patient.notes")
        reader = self._software_protector(secret_key="outra-chave-completamente-diferente")
        with self.assertRaises(DataProtectionError):
            reader.decrypt_text(ciphered, purpose="patient.notes")

    @unittest.skipUnless(os.name == "nt", "gerar blob DPAPI real exige Windows")
    def test_normalize_rewraps_dpapi_blob_to_software_backend(self) -> None:
        """Valida a migração DPAPI → software: normalize recifra para o backend ativo.

        Na máquina Windows de origem, trocar o
        backend para software faz os migradores de boot recifrarem tudo em
        AES-GCM portável (decifrável em qualquer máquina com a APP_SECRET_KEY).
        """
        dpapi_writer = DataProtector(
            enabled=True,
            backend="dpapi",
            secret_key=self.SECRET,
        )
        dpapi_value = dpapi_writer.encrypt_text("Migração Portável", purpose="patient.full_name")
        self.assertTrue(dpapi_value.startswith(DataProtector.TEXT_MARKER))

        software_protector = self._software_protector()
        normalized = software_protector.normalize_encrypted_text(
            dpapi_value, purpose="patient.full_name"
        )
        self.assertTrue(normalized.startswith(DataProtector.SOFTWARE_TEXT_MARKER))
        self.assertEqual(
            software_protector.decrypt_text(normalized, purpose="patient.full_name"),
            "Migração Portável",
        )

    @unittest.skipUnless(os.name == "nt", "DPAPI somente no Windows")
    def test_dpapi_reader_decrypts_software_blob(self) -> None:
        """Valida leitura cruzada: protetor DPAPI decifra blob do backend de software.

        Importante para transições graduais — o marcador do valor, e não o
        backend ativo, decide o algoritmo de leitura.
        """
        software_writer = self._software_protector()
        ciphered = software_writer.encrypt_text("leitura cruzada", purpose="patient.notes")
        dpapi_reader = DataProtector(
            enabled=True,
            backend="dpapi",
            secret_key=self.SECRET,
        )
        self.assertEqual(
            dpapi_reader.decrypt_text(ciphered, purpose="patient.notes"),
            "leitura cruzada",
        )


class SoftwareBackendEncryptionAtRestTests(unittest.TestCase):
    """Prova ponta a ponta que PII fica cifrada no PostgreSQL com o backend de software.

    Espelho multiplataforma do EncryptionAtRestTests (que é Windows-only por
    depender de DPAPI): roda também no CI Ubuntu e valida o modo de cifra que
    valerá em produção Linux.
    """

    SECRET = "chave-de-teste-segura"

    def setUp(self) -> None:
        """Prepara o ambiente isolado necessário para cada teste."""
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        self.base_path = temp_root / f"encryption_sw_{self._testMethodName}"
        if self.base_path.exists():
            shutil.rmtree(self.base_path, ignore_errors=True)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.database_path = self.base_path / "test.db"
        self.exports_dir = self.base_path / "exports"
        self.provider = MockBiometricProvider()
        self.protector = DataProtector(
            enabled=True,
            backend="software",
            secret_key=self.SECRET,
        )
        require_postgres_url()
        drop_test_schema(self.database_path)

    def tearDown(self) -> None:
        """Remove os artefatos temporários gerados durante o teste."""
        drop_test_schema(self.database_path)
        shutil.rmtree(self.base_path, ignore_errors=True)

    def test_sensitive_values_are_ciphered_with_software_backend(self) -> None:
        """Valida que PII e comprovantes ficam cifrados sem DPAPI (backend de software)."""
        patient_service = PatientService(
            database_path=self.database_path,
            biometric_provider=self.provider,
            data_protector=self.protector,
            initialize_runtime=True,
        )
        attendance_service = AttendanceService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            biometric_provider=self.provider,
            data_protector=self.protector,
            initialize_runtime=True,
        )

        patient = patient_service.create_patient(
            full_name="Sofia Portável",
            document_id="DOC-SW-1",
            medical_record="PRONT-SW-1",
            birth_date="05/06/1975",
            phone="31988887777",
            notes="Paciente do backend de software",
            biometric_sample="token-software",
            photo_data=PHOTO_DATA_URL,
        )
        record = attendance_service.register_attendance(
            patient_id=patient.id,
            biometric_sample="token-software",
            notes="Atendimento cifrado sem DPAPI",
        )

        with get_connection(database_path=self.database_path) as connection:
            row = connection.execute(
                """
                SELECT full_name, document_id, medical_record, birth_date,
                       phone, notes, biometric_template, photo_data
                FROM patients
                WHERE id = %s
                """,
                (patient.id,),
            ).fetchone()
            record_row = connection.execute(
                "SELECT notes, exported_file FROM attendance_records WHERE id = %s",
                (record.id,),
            ).fetchone()

        for column, value in row.items():
            self.assertTrue(
                value.startswith(DataProtector.SOFTWARE_TEXT_MARKER),
                f"coluna patients.{column} deveria estar cifrada com o backend de software",
            )
        for column, value in record_row.items():
            self.assertTrue(
                value.startswith(DataProtector.SOFTWARE_TEXT_MARKER),
                f"coluna attendance_records.{column} deveria estar cifrada",
            )

        # O comprovante em disco também precisa sair cifrado e legível de volta.
        receipt_path = attendance_service.resolve_receipt_path(record.exported_file)
        self.assertIsNotNone(receipt_path)
        payload = receipt_path.read_bytes()
        self.assertNotIn(b"Sofia Port", payload)
        self.assertIn(
            "Sofia Portável",
            attendance_service.read_receipt(record.exported_file),
        )


if __name__ == "__main__":
    unittest.main()
