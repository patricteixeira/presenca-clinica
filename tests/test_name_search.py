"""Testes do índice de trigramas de nome (M-03).

Cobre dois níveis:
  1. Lógica pura de PatientLookupIndex (sem banco) — roda em qualquer ambiente.
  2. Integração com PostgreSQL — busca por nome, migração e anonimização.
"""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from app.services.patient_lookup_index import PatientLookupIndex
from app.services.patient_service import PatientService
from tests.postgres_helpers import drop_test_schema, require_postgres_url

_SECRET = "test-secret-key-for-name-trigrams"


class PatientLookupIndexTrigramTests(unittest.TestCase):
    """Testa lógica de trigramas sem banco de dados."""

    def setUp(self) -> None:
        self.index = PatientLookupIndex(secret_key=_SECRET)

    # ── _normalize_name ──────────────────────────────────────────────────────

    def test_normalize_name_casefold_and_strip_diacritics(self) -> None:
        """Casefold + remoção de diacríticos + só alfanumérico."""
        self.assertEqual(self.index._normalize_name("João SILVA"), "joaosilva")

    def test_normalize_name_removes_spaces_and_hyphens(self) -> None:
        """Espaços e hífens são removidos."""
        self.assertEqual(self.index._normalize_name("Maria-José da Silva"), "mariajosedasilva")

    def test_normalize_name_empty(self) -> None:
        self.assertEqual(self.index._normalize_name(""), "")

    def test_normalize_name_all_non_alnum(self) -> None:
        """Strings com só pontuação viram string vazia."""
        self.assertEqual(self.index._normalize_name("--- !!!"), "")

    # ── name_trigram_tokens ──────────────────────────────────────────────────

    def test_trigram_tokens_short_name_returns_empty(self) -> None:
        """Nome normalizado com menos de 3 chars retorna lista vazia."""
        self.assertEqual(self.index.name_trigram_tokens("ab"), [])
        self.assertEqual(self.index.name_trigram_tokens("á"), [])  # normaliza para "a" (1 char)

    def test_trigram_tokens_exact_3_chars(self) -> None:
        """Nome normalizado com exatamente 3 chars gera exatamente 1 token."""
        tokens = self.index.name_trigram_tokens("Ana")
        self.assertEqual(len(tokens), 1)

    def test_trigram_tokens_longer_name_generates_multiple(self) -> None:
        """Nome de 5 chars → 3 trigramas."""
        tokens = self.index.name_trigram_tokens("Maria")  # normaliza p/ "maria" (5 chars)
        self.assertEqual(len(tokens), 3)  # "mar", "ari", "ria"

    def test_trigram_tokens_list_is_sorted(self) -> None:
        """Tokens devem estar em ordem estável para comparações em testes."""
        tokens = self.index.name_trigram_tokens("Maria Silva")
        self.assertEqual(tokens, sorted(tokens))

    def test_trigram_tokens_diacritics_stripped(self) -> None:
        """'João' e 'Joao' geram os mesmos tokens."""
        self.assertEqual(
            self.index.name_trigram_tokens("João"),
            self.index.name_trigram_tokens("Joao"),
        )

    def test_trigram_tokens_each_is_16_hex_chars(self) -> None:
        """Cada token é 16 chars hexadecimais (truncagem de HMAC-SHA256)."""
        tokens = self.index.name_trigram_tokens("Carlos Alberto")
        for token in tokens:
            self.assertEqual(len(token), 16)
            self.assertTrue(all(c in "0123456789abcdef" for c in token))

    # ── name_search_tokens ───────────────────────────────────────────────────

    def test_search_tokens_short_term_returns_empty(self) -> None:
        """Termos normalizados com menos de 3 chars retornam lista vazia."""
        self.assertEqual(self.index.name_search_tokens("ma"), [])
        self.assertEqual(self.index.name_search_tokens("á"), [])  # normaliza para "a"

    def test_search_tokens_are_subset_of_name_tokens(self) -> None:
        """Todos os tokens do termo 'silva' estão nos tokens de 'Maria Silva'."""
        name_tokens = set(self.index.name_trigram_tokens("Maria Silva"))
        search_tokens = self.index.name_search_tokens("silva")
        for token in search_tokens:
            self.assertIn(token, name_tokens)

    def test_search_tokens_diacritics_match_without_diacritics(self) -> None:
        """Token de 'joão' (com diacrítico) está nos tokens de 'Joao' (sem)."""
        name_tokens = set(self.index.name_trigram_tokens("Joao Silva"))
        search_tokens = self.index.name_search_tokens("joão")
        for token in search_tokens:
            self.assertIn(token, name_tokens)

    def test_search_tokens_full_name_subsets_stored_tokens(self) -> None:
        """Tokens de busca pelo nome completo são subconjunto dos tokens armazenados."""
        full_name = "Ana Beatriz Carvalho"
        name_tokens = set(self.index.name_trigram_tokens(full_name))
        for term in ["ana", "beatriz", "carv"]:
            search_tokens = self.index.name_search_tokens(term)
            for token in search_tokens:
                self.assertIn(token, name_tokens, f"token de '{term}' não encontrado")

    def test_unrelated_name_tokens_are_not_in_stored_tokens(self) -> None:
        """Tokens de 'pedro' não estão nos tokens de 'Maria Silva'."""
        name_tokens = set(self.index.name_trigram_tokens("Maria Silva"))
        search_tokens = self.index.name_search_tokens("pedro")
        # Há probabilidade mínima de colisão com truncagem a 16 chars; aceitável aqui.
        overlap = name_tokens & set(search_tokens)
        self.assertEqual(overlap, set(), f"colisão inesperada: {overlap}")

    # ── consistência entre pepper e chave ────────────────────────────────────

    def test_different_secret_keys_produce_different_tokens(self) -> None:
        """Chaves distintas produzem tokens distintos — pepper é efetivo."""
        idx_a = PatientLookupIndex(secret_key="chave-a")
        idx_b = PatientLookupIndex(secret_key="chave-b")
        self.assertNotEqual(
            idx_a.name_trigram_tokens("Carlos"),
            idx_b.name_trigram_tokens("Carlos"),
        )


class NameSearchIntegrationTests(unittest.TestCase):
    """Testes de integração com PostgreSQL para busca por nome via índice GIN."""

    def setUp(self) -> None:
        temp_root = Path(__file__).resolve().parents[1] / "tests_runtime"
        self.base_path = temp_root / self._testMethodName
        if self.base_path.exists():
            shutil.rmtree(self.base_path, ignore_errors=True)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.database_path = self.base_path / "test.db"
        self.exports_dir = self.base_path / "exports"
        require_postgres_url()
        # B-02: dropa schema residual de runs anteriores antes de (re)criar o serviço.
        # O arquivo test.db nunca é criado fisicamente (PostgreSQL), então o glob no
        # tearDown pode não encontrá-lo. Fazer o drop aqui garante isolamento completo.
        drop_test_schema(self.database_path)
        self.patient_service = PatientService(
            database_path=self.database_path,
            exports_dir=self.exports_dir,
            initialize_runtime=True,
        )

    def tearDown(self) -> None:
        drop_test_schema(self.database_path)
        shutil.rmtree(self.base_path, ignore_errors=True)

    def _create(self, full_name: str, document_id: str, medical_record: str = "") -> int:
        p = self.patient_service.create_patient(
            full_name=full_name,
            document_id=document_id,
            medical_record=medical_record or f"PRONT-{document_id}",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="amostra-teste-nome-search",
        )
        return p.id

    # ── busca básica ─────────────────────────────────────────────────────────

    def test_search_by_name_finds_correct_patient(self) -> None:
        """Busca por 'silva' encontra 'Maria Silva', não 'João Santos'."""
        id_silva = self._create("Maria Silva", "CPF-001")
        self._create("João Santos", "CPF-002")

        results, _ = self.patient_service.page_patients(search="silva")
        ids = [p.id for p in results]
        self.assertIn(id_silva, ids)
        self.assertNotIn(
            next(p.id for p in self.patient_service.list_patients() if p.full_name == "João Santos"),
            ids,
        )

    def test_search_term_too_short_returns_empty(self) -> None:
        """Termos normalizados com menos de 3 chars retornam vazio — sem scan total."""
        self._create("Maria Silva", "CPF-003")

        results, total = self.patient_service.page_patients(search="ma")
        self.assertEqual(results, [])
        self.assertEqual(total, 0)

    def test_search_exact_3_chars_works(self) -> None:
        """Termo de 3 chars já é suficiente para acionar o índice."""
        self._create("Ana Paula", "CPF-004")

        results, _ = self.patient_service.page_patients(search="ana")
        ids = [p.id for p in results]
        self.assertTrue(any(p.full_name == "Ana Paula" for p in results), ids)

    # ── normalização de diacríticos ──────────────────────────────────────────

    def test_search_without_diacritics_finds_patient_with_diacritics(self) -> None:
        """'joao' encontra 'João Álvaro'."""
        pid = self._create("João Álvaro", "CPF-005")

        results, _ = self.patient_service.page_patients(search="joao")
        ids = [p.id for p in results]
        self.assertIn(pid, ids)

    def test_search_with_diacritics_finds_patient_without_diacritics(self) -> None:
        """'joão' encontra 'Joao Silva'."""
        pid = self._create("Joao Silva", "CPF-006")

        results, _ = self.patient_service.page_patients(search="joão")
        ids = [p.id for p in results]
        self.assertIn(pid, ids)

    def test_search_accent_variant_does_not_find_unrelated(self) -> None:
        """'pedro' não encontra 'Maria Silva'."""
        self._create("Maria Silva", "CPF-007")

        results, _ = self.patient_service.page_patients(search="pedro")
        self.assertEqual(results, [])

    # ── migração ─────────────────────────────────────────────────────────────

    def test_migration_populates_trigrams_for_existing_patients(self) -> None:
        """Migração popula full_name_trigrams para pacientes criados antes da feature."""
        from app.database import get_connection

        pid = self._create("Carlos Eduardo", "CPF-008")

        # Força array vazio, simulando dado legado anterior à feature.
        with get_connection(database_path=self.database_path) as conn:
            conn.execute(
                "UPDATE patients SET full_name_trigrams = '{}'::TEXT[] WHERE id = %s",
                (pid,),
            )
        # Verifica que busca não retorna o paciente com trigrams zerados.
        before, _ = self.patient_service.page_patients(search="carlos")
        self.assertNotIn(pid, [p.id for p in before])

        # Roda migração e verifica que a busca passa a funcionar.
        self.patient_service.repository.migrate_name_trigrams()
        after, _ = self.patient_service.page_patients(search="carlos")
        self.assertIn(pid, [p.id for p in after])

    # ── anonimização ─────────────────────────────────────────────────────────

    def test_anonymization_clears_trigrams_and_patient_disappears_from_search(self) -> None:
        """Após anonimização, paciente não aparece na busca por nome."""
        pid = self._create("Fernanda Costa", "CPF-009")

        # Confirma presença antes.
        before, _ = self.patient_service.page_patients(search="fernanda")
        self.assertIn(pid, [p.id for p in before])

        # Anonimiza.
        self.patient_service.remove_patient_from_system(pid)

        # Após anonimização é_active=FALSE → não aparece em nenhuma busca.
        after, _ = self.patient_service.page_patients(search="fernanda")
        self.assertNotIn(pid, [p.id for p in after])

    # ── múltiplos resultados e ordenação ────────────────────────────────────

    def test_search_returns_multiple_matching_patients(self) -> None:
        """Busca por 'silva' retorna todos os pacientes com 'silva' no nome."""
        ids = [
            self._create("Maria Silva", "CPF-010"),
            self._create("José da Silva", "CPF-011"),
            self._create("Ana Silva Pereira", "CPF-012"),
        ]
        self._create("Roberto Santos", "CPF-013")

        results, total = self.patient_service.page_patients(search="silva")
        result_ids = [p.id for p in results]
        for pid in ids:
            self.assertIn(pid, result_ids)
        self.assertEqual(total, 3)

    def test_update_patient_refreshes_trigrams(self) -> None:
        """Ao atualizar nome do paciente, busca pelo novo nome funciona."""
        pid = self._create("Roberto Antunes", "CPF-014")

        # Antes da atualização, busca pelo novo nome não encontra.
        before, _ = self.patient_service.page_patients(search="gomes")
        self.assertNotIn(pid, [p.id for p in before])

        # Atualiza nome.
        self.patient_service.update_patient(
            pid,
            full_name="Roberto Gomes",
            document_id="CPF-014",
            medical_record="PRONT-CPF-014",
            birth_date="",
            phone="",
            notes="",
            biometric_sample="",
        )

        # Após atualização, busca pelo novo nome encontra.
        after, _ = self.patient_service.page_patients(search="gomes")
        self.assertIn(pid, [p.id for p in after])

        # Busca pelo nome antigo não encontra mais.
        old_search, _ = self.patient_service.page_patients(search="antunes")
        self.assertNotIn(pid, [p.id for p in old_search])


if __name__ == "__main__":
    unittest.main()
