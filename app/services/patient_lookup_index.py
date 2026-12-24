"""Índices cegos usados na busca de pacientes por identificador e nome."""

from __future__ import annotations

import hashlib
import hmac
import unicodedata


class PatientLookupIndex:
    """Deriva hashes protegidos de CPF/documento, prontuário/laudo e nome."""

    def __init__(self, *, secret_key: str) -> None:
        """Inicializa a instância com o segredo usado nos índices auxiliares."""
        clean = (secret_key or "").strip()
        if not clean:
            # C-04: um pepper estático de fallback torna
            # o índice cego reversível por qualquer um que conheça o código. Sem segredo
            # institucional, recusamos construir o componente.
            raise RuntimeError(
                "PatientLookupIndex exige APP_SECRET_KEY não-vazia para proteger o índice cego."
            )
        self.secret_key = clean

    def document_lookup_value(self, document_id: str) -> str:
        """Calcula o índice cego estável do CPF/documento normalizado."""
        normalized_document = self._normalize_document(document_id)
        if not normalized_document:
            return ""
        return self._protected_digest("patient.document_id_lookup", normalized_document)

    def medical_record_lookup_value(self, medical_record: str) -> str:
        """Calcula o índice cego estável do prontuário normalizado."""
        normalized_record = medical_record.strip().casefold()
        if not normalized_record:
            return ""
        return self._protected_digest("patient.medical_record_lookup", normalized_record)

    def name_trigram_tokens(self, full_name: str) -> list[str]:
        """Computa tokens de trigramas cegos para armazenar em full_name_trigrams.

        M-03: usado ao criar ou atualizar paciente para popular o índice GIN.
        Retorna lista vazia se o nome normalizado tiver menos de 3 caracteres.
        O mesmo pepper do segredo institucional protege os tokens contra enumeração.
        """
        normalized = self._normalize_name(full_name)
        if len(normalized) < 3:
            return []
        trigrams = {normalized[i:i + 3] for i in range(len(normalized) - 2)}
        return sorted(
            self._protected_digest("patient.name_trigram", trigram)[:16]
            for trigram in trigrams
        )

    def name_search_tokens(self, term: str) -> list[str]:
        """Computa tokens de trigramas cegos para consultar o índice GIN de nomes.

        M-03: a consulta SQL usa containment (@>): todos os tokens do termo devem estar
        presentes em full_name_trigrams para o paciente ser shortlistado.
        Retorna lista vazia se o termo normalizado tiver menos de 3 caracteres, recusando
        buscas amplas demais que forçariam varredura desnecessária.
        """
        normalized = self._normalize_name(term)
        if len(normalized) < 3:
            return []
        trigrams = {normalized[i:i + 3] for i in range(len(normalized) - 2)}
        return [
            self._protected_digest("patient.name_trigram", trigram)[:16]
            for trigram in trigrams
        ]

    def _protected_digest(self, namespace: str, value: str) -> str:
        """Calcula um digest protegido para os índices auxiliares."""
        return hmac.new(
            self.secret_key.encode("utf-8"),
            f"{namespace}|{value}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    @staticmethod
    def _normalize_document(document_id: str) -> str:
        """Normaliza CPF/documento para busca e unicidade sem guardar o valor em claro."""
        return "".join(
            character
            for character in document_id.strip().casefold()
            if character.isalnum()
        )

    @staticmethod
    def _normalize_name(name: str) -> str:
        """Normaliza nome para trigramas: casefold, sem diacríticos, só alfanumérico.

        M-03: normalização idêntica em armazenamento e em busca; garante que
        'joao' encontre 'João' e vice-versa. Espaços, hífens e acentos são removidos
        para que os trigramas sejam robustos a variações de digitação.
        """
        decomposed = unicodedata.normalize("NFKD", (name or "").casefold())
        stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
        return "".join(c for c in stripped if c.isalnum())
