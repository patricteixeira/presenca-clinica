from __future__ import annotations

import base64
import binascii
import hashlib
import os
from ctypes import POINTER, Structure, byref, cast, create_string_buffer, memset, string_at
from ctypes import wintypes
from typing import Any

from app.config import (
    APP_ALLOW_PLAINTEXT_AT_REST,
    APP_DATA_PROTECTION_CONTEXT,
    APP_DATA_PROTECTION_LEGACY_CONTEXTS,
    APP_DPAPI_SCOPE,
    APP_ENCRYPT_DATA_AT_REST,
    APP_ENCRYPTION_BACKEND,
    APP_ENV,
    DEV_FALLBACK_SECRET_KEY,
)
from app.services.data_protection_envelope import (
    SOFTWARE_PAYLOAD_MARKER as SOFTWARE_ENVELOPE_MARKER,
    is_software_envelope_payload,
    protect_with_software_envelope,
    unprotect_with_software_envelope,
)

if os.name == "nt":
    from ctypes import windll as _native_windll
else:  # sem cobertura automatica; pragma: no cover
    _native_windll = None

# O type checker resolve `os.name` estaticamente por plataforma: no Linux o ramo
# do Windows é inalcançável e `windll` seria declarado só como `None`, quebrando
# `pyright app` na CI (Ubuntu); no Windows acontece o inverso. Anotar como `Any`
# mantém o módulo verificável nas duas plataformas sem mascarar nada relevante —
# chamadas FFI ao DPAPI não são tipáveis de qualquer forma, e quem garante a
# segurança em runtime é o guard `_dpapi_available()` (`windll is not None`),
# checado antes de toda chamada nativa.
windll: Any = _native_windll


class _DataBlob(Structure):
    """Representa a estrutura nativa usada nas chamadas ao DPAPI."""
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", POINTER(wintypes.BYTE)),
    ]


class DataProtectionError(RuntimeError):
    """Representa um erro de domínio ligado à proteção de dados."""
    pass


class DataProtector:
    """Representa o protetor de dados no contexto da aplicação.

    Dois backends de cifra:

    - ``dpapi``    — DPAPI nativo do Windows (chave presa à máquina/conta).
    - ``software`` — envelope AES-256-GCM derivado de APP_SECRET_KEY, portável
      entre plataformas (é o backend dos deploys Linux/Docker).

    A ESCRITA usa o backend ativo; a LEITURA é decidida pelo marcador gravado no
    próprio valor, de modo que dados de um backend continuam legíveis após a
    troca para o outro (os migradores de boot convergem tudo para o backend
    ativo via ``normalize_*``).
    """
    TEXT_MARKER = "enc:v2:dpapi:"
    LEGACY_TEXT_MARKER = "enc:v1:dpapi:"
    SOFTWARE_TEXT_MARKER = "enc:v2:sw:"
    FILE_MARKER = b"enc:v2:dpapi:"
    LEGACY_FILE_MARKER = b"enc:v1:dpapi\n"
    SOFTWARE_PAYLOAD_MARKER = SOFTWARE_ENVELOPE_MARKER
    _CRYPTPROTECT_UI_FORBIDDEN = 0x01
    _CRYPTPROTECT_LOCAL_MACHINE = 0x04

    def __init__(
        self,
        *,
        enabled: bool = APP_ENCRYPT_DATA_AT_REST,
        backend: str = APP_ENCRYPTION_BACKEND,
        scope: str = APP_DPAPI_SCOPE,
        secret_key: str = DEV_FALLBACK_SECRET_KEY,
        context_label: str = APP_DATA_PROTECTION_CONTEXT,
        legacy_scopes: tuple[str, ...] | None = None,
        legacy_context_labels: tuple[str, ...] | None = None,
    ) -> None:
        """Inicializa a instância com as dependências e configurações necessárias."""
        self.enabled = enabled
        self.scope = scope.strip().lower() or "user"
        clean_secret = (secret_key or "").strip()
        if not clean_secret:
            # C-04 / M-07: sem segredo institucional, a entropia do DPAPI e o envelope de
            # software ficam com base previsível. Recusamos construir; o caller precisa
            # injetar APP_SECRET_KEY (em produção) ou usar DEV_FALLBACK_SECRET_KEY (em dev).
            raise RuntimeError(
                "DataProtector exige APP_SECRET_KEY não-vazia "
                "(em dev, defina APP_SECRET_KEY ou rode na pasta com data/app_secret.key)."
            )
        self.secret_key = clean_secret
        self.context_label = context_label.strip() or APP_DATA_PROTECTION_CONTEXT
        if self.scope not in {"machine", "user"}:
            raise ValueError("APP_DPAPI_SCOPE deve ser 'machine' ou 'user'.")
        if legacy_scopes is None:
            alternate = "machine" if self.scope == "user" else "user"
            self.legacy_scopes = (alternate,)
        else:
            self.legacy_scopes = tuple(
                item.strip().lower()
                for item in legacy_scopes
                if item and item.strip().lower() in {"machine", "user"} and item.strip().lower() != self.scope
            )
        if legacy_context_labels is None:
            self.legacy_context_labels = tuple(
                item.strip()
                for item in APP_DATA_PROTECTION_LEGACY_CONTEXTS
                if item.strip() and item.strip() != self.context_label
            )
        else:
            self.legacy_context_labels = tuple(
                item.strip()
                for item in legacy_context_labels
                if item and item.strip() and item.strip() != self.context_label
            )
        if not self.enabled and APP_ENV == "production" and not APP_ALLOW_PLAINTEXT_AT_REST:
            # Recomendação de segurança 2026-05-31, item 1: produção nunca grava
            # PII em claro silenciosamente. O override espelha o guard do provider
            # biométrico simulado: é uma decisão explícita, não um default.
            raise DataProtectionError(
                "APP_ENCRYPT_DATA_AT_REST=false em produção gravaria PII de pacientes "
                "em claro no banco. Reative a criptografia em repouso ou defina "
                "APP_ALLOW_PLAINTEXT_AT_REST=true apenas se a infraestrutura cifrar os "
                "dados por fora (ex.: TDE/volume cifrado) e o risco tiver sido aceito."
            )
        self.backend = self._resolve_backend(backend)

    def encrypt_text(self, value: str | None, *, purpose: str) -> str | None:
        """Criptografa texto com o backend ativo (DPAPI ou envelope de software)."""
        if value is None or value == "" or not self.enabled:
            return value
        if self.is_encrypted_text(value):
            return value
        if self.backend == "software":
            protected = self._protect_with_software_envelope(
                value.encode("utf-8"),
                purpose=purpose,
                scope=self.scope,
                context_label=self.context_label,
            )
            marker = self.SOFTWARE_TEXT_MARKER
        else:
            protected = self._protect(value.encode("utf-8"), purpose=purpose)
            marker = self.TEXT_MARKER
        encoded = base64.urlsafe_b64encode(protected).decode("ascii")
        return f"{marker}{self.scope}:{encoded}"

    def decrypt_text(self, value: str | None, *, purpose: str) -> str | None:
        """Descriptografa texto aceitando ambos os formatos (DPAPI e software).

        O marcador gravado no valor — e não o backend ativo — decide o algoritmo,
        para que dados existentes continuem legíveis após uma troca de backend
        (e para que um restore com a cifra desligada ainda leia o histórico).
        """
        if value is None or value == "":
            return value
        if not self.is_encrypted_text(value):
            return value
        value_backend, _, protected = self._decode_text_ciphertext(value)
        decrypted, _, _ = self._unprotect_text_using_candidates(
            protected,
            value_backend=value_backend,
            purpose=purpose,
        )
        return decrypted.decode("utf-8")

    def normalize_encrypted_text(self, value: str | None, *, purpose: str) -> str | None:
        """Converge o valor para o backend/escopo/contexto ativos, recifrando se preciso.

        É o mecanismo de migração usado pelos migradores de boot: trocar o backend
        (ex.: DPAPI → software antes de mudar de sistema) recifra todo o acervo na subida
        seguinte, sem ferramenta externa.
        """
        if value is None or value == "" or not self.enabled:
            return value
        if not self.is_encrypted_text(value):
            return self.encrypt_text(value, purpose=purpose)
        value_backend, encoded_scope, protected = self._decode_text_ciphertext(value)
        decrypted, scope_used, context_used = self._unprotect_text_using_candidates(
            protected,
            value_backend=value_backend,
            purpose=purpose,
        )
        if (
            value_backend == self.backend
            and encoded_scope == self.scope
            and scope_used == self.scope
            and context_used == self.context_label
        ):
            return value
        return self.encrypt_text(decrypted.decode("utf-8"), purpose=purpose)

    def encrypt_file_payload(self, payload: bytes, *, purpose: str) -> bytes:
        """Criptografa o conteúdo binário de um arquivo protegido.

        Com a cifra desligada os arquivos AINDA saem protegidos pelo envelope de
        software (comprovantes nunca vão em claro para o disco) — comportamento
        histórico preservado.
        """
        if not payload or self.is_encrypted_file_payload(payload):
            return payload
        if self.enabled and self.backend == "dpapi":
            protected = self._protect(payload, purpose=purpose)
        else:
            protected = self._protect_with_software_envelope(
                payload,
                purpose=purpose,
                scope=self.scope,
                context_label=self.context_label,
            )
        return self.FILE_MARKER + self.scope.encode("ascii") + b"\n" + base64.urlsafe_b64encode(protected)

    def decrypt_file_payload(self, payload: bytes, *, purpose: str) -> bytes:
        """Descriptografa o conteúdo binário de um arquivo protegido.

        O algoritmo de leitura é decidido pelo conteúdo do blob interno (envelope
        de software tem marcador próprio; o restante é DPAPI), permitindo ler
        arquivos gravados por qualquer backend.
        """
        if not payload or not self.is_encrypted_file_payload(payload):
            return payload
        _, protected = self._decode_file_ciphertext(payload)
        if is_software_envelope_payload(protected):
            decrypted, _, _ = self._unprotect_software_using_candidates(protected, purpose=purpose)
        else:
            decrypted, _, _ = self._unprotect_using_candidates(protected, purpose=purpose)
        return decrypted

    def normalize_encrypted_file_payload(self, payload: bytes, *, purpose: str) -> bytes:
        """Normaliza o formato criptografado do conteúdo binário de um arquivo."""
        if not payload:
            return payload
        if not self.is_encrypted_file_payload(payload):
            return self.encrypt_file_payload(payload, purpose=purpose)
        encoded_scope, protected = self._decode_file_ciphertext(payload)
        value_is_software = is_software_envelope_payload(protected)
        if value_is_software:
            decrypted, scope_used, context_used = self._unprotect_software_using_candidates(
                protected,
                purpose=purpose,
            )
        else:
            decrypted, scope_used, context_used = self._unprotect_using_candidates(
                protected,
                purpose=purpose,
            )
        # Backend que uma nova escrita usaria hoje — se difere do backend do blob
        # atual, recifra para convergir o acervo (mesma regra dos campos de texto).
        target_is_software = not (self.enabled and self.backend == "dpapi")
        if (
            value_is_software == target_is_software
            and encoded_scope == self.scope
            and scope_used == self.scope
            and context_used == self.context_label
        ):
            return payload
        return self.encrypt_file_payload(decrypted, purpose=purpose)

    @classmethod
    def is_encrypted_text(cls, value: str) -> bool:
        """Verifica se o texto está criptografado (qualquer backend/versão)."""
        return (
            value.startswith(cls.TEXT_MARKER)
            or value.startswith(cls.LEGACY_TEXT_MARKER)
            or value.startswith(cls.SOFTWARE_TEXT_MARKER)
        )

    @classmethod
    def _resolve_backend(cls, backend: str) -> str:
        """Resolve o backend efetivo de cifra para a plataforma atual."""
        clean = (backend or "auto").strip().lower() or "auto"
        if clean not in {"auto", "dpapi", "software"}:
            raise ValueError(
                "APP_ENCRYPTION_BACKEND deve ser 'auto', 'dpapi' ou 'software'."
            )
        if clean == "auto":
            return "dpapi" if cls._dpapi_available() else "software"
        if clean == "dpapi" and not cls._dpapi_available():
            raise DataProtectionError(
                "APP_ENCRYPTION_BACKEND=dpapi exige o DPAPI do Windows. Nesta "
                "plataforma use 'software' (AES-256-GCM derivado de APP_SECRET_KEY) "
                "ou deixe 'auto'."
            )
        return clean

    @staticmethod
    def _dpapi_available() -> bool:
        """Informa se o DPAPI nativo do Windows está disponível neste processo."""
        return windll is not None

    @classmethod
    def is_encrypted_file_payload(cls, payload: bytes) -> bool:
        """Informa se o conteúdo binário recebido já está em formato criptografado."""
        return payload.startswith(cls.FILE_MARKER) or payload.startswith(cls.LEGACY_FILE_MARKER)

    @classmethod
    def _decode_text_ciphertext(cls, value: str) -> tuple[str, str, bytes]:
        """Decodifica texto criptografado em (backend_do_valor, escopo, blob)."""
        try:
            if value.startswith(cls.SOFTWARE_TEXT_MARKER):
                suffix = value[len(cls.SOFTWARE_TEXT_MARKER) :]
                scope, encoded = suffix.split(":", 1)
                return "software", scope, base64.urlsafe_b64decode(encoded.encode("ascii"))
            if value.startswith(cls.TEXT_MARKER):
                suffix = value[len(cls.TEXT_MARKER) :]
                scope, encoded = suffix.split(":", 1)
                return "dpapi", scope, base64.urlsafe_b64decode(encoded.encode("ascii"))
            if value.startswith(cls.LEGACY_TEXT_MARKER):
                encoded = value[len(cls.LEGACY_TEXT_MARKER) :]
                return "dpapi", "", base64.urlsafe_b64decode(encoded.encode("ascii"))
        except (ValueError, TypeError, UnicodeDecodeError, binascii.Error) as error:
            raise DataProtectionError("Formato de texto criptografado inválido.") from error
        raise DataProtectionError("Formato de texto criptografado inválido.")

    def _unprotect_text_using_candidates(
        self,
        protected: bytes,
        *,
        value_backend: str,
        purpose: str,
    ) -> tuple[bytes, str, str]:
        """Desprotege texto escolhendo o algoritmo pelo backend gravado no valor."""
        if value_backend == "software":
            return self._unprotect_software_using_candidates(protected, purpose=purpose)
        return self._unprotect_using_candidates(protected, purpose=purpose)

    @classmethod
    def _decode_file_ciphertext(cls, payload: bytes) -> tuple[str, bytes]:
        """Decodifica o arquivo criptografado."""
        try:
            if payload.startswith(cls.FILE_MARKER):
                suffix = payload[len(cls.FILE_MARKER) :]
                scope_bytes, encoded = suffix.split(b"\n", 1)
                return scope_bytes.decode("ascii"), base64.urlsafe_b64decode(encoded)
            if payload.startswith(cls.LEGACY_FILE_MARKER):
                encoded = payload[len(cls.LEGACY_FILE_MARKER) :]
                return "", base64.urlsafe_b64decode(encoded)
        except (ValueError, TypeError, UnicodeDecodeError, binascii.Error) as error:
            raise DataProtectionError("Formato de arquivo criptografado inválido.") from error
        raise DataProtectionError("Formato de arquivo criptografado inválido.")

    def _protect(self, payload: bytes, *, purpose: str, scope: str | None = None) -> bytes:
        """Protege o conteúdo informado com o DPAPI nativo."""
        input_blob, _input_buffer = self._blob_from_bytes(payload)
        entropy_blob, _entropy_buffer = self._blob_from_bytes(
            self._entropy_bytes(purpose, context_label=self.context_label)
        )
        output_blob = _DataBlob()
        flags = self._CRYPTPROTECT_UI_FORBIDDEN
        if (scope or self.scope) == "machine":
            flags |= self._CRYPTPROTECT_LOCAL_MACHINE
        success = windll.crypt32.CryptProtectData(
            byref(input_blob),
            None,
            byref(entropy_blob),
            None,
            None,
            flags,
            byref(output_blob),
        )
        if not success:
            raise DataProtectionError("Falha ao criptografar os dados com DPAPI.")
        return self._consume_blob(output_blob)

    def _unprotect(
        self,
        payload: bytes,
        *,
        purpose: str,
        scope: str | None = None,
        context_label: str | None = None,
    ) -> bytes:
        """Desprotege o conteúdo informado com o DPAPI nativo."""
        input_blob, _input_buffer = self._blob_from_bytes(payload)
        entropy_blob, _entropy_buffer = self._blob_from_bytes(
            self._entropy_bytes(purpose, context_label=context_label or self.context_label)
        )
        output_blob = _DataBlob()
        flags = self._CRYPTPROTECT_UI_FORBIDDEN
        if (scope or self.scope) == "machine":
            flags |= self._CRYPTPROTECT_LOCAL_MACHINE
        success = windll.crypt32.CryptUnprotectData(
            byref(input_blob),
            None,
            byref(entropy_blob),
            None,
            None,
            flags,
            byref(output_blob),
        )
        if not success:
            raise DataProtectionError("Falha ao descriptografar os dados com DPAPI.")
        return self._consume_blob(output_blob)

    def _unprotect_using_candidates(
        self,
        payload: bytes,
        *,
        purpose: str,
    ) -> tuple[bytes, str, str]:
        """Desprotege conteúdo DPAPI usando os candidatos disponíveis."""
        if not self._dpapi_available():
            # Migração de um backup do Windows para Linux. Sem
            # este guard o payload cru vazava e estourava UnicodeDecodeError em
            # qualquer leitura de paciente — 500 sem diagnóstico.
            raise DataProtectionError(
                "O valor foi cifrado com o DPAPI do Windows e não pode ser decifrado "
                "nesta plataforma. Recifre os dados no Windows de origem trocando "
                "APP_ENCRYPTION_BACKEND para 'software' (os migradores de boot "
                "convergem o acervo) antes de mover o banco."
            )
        last_error: Exception | None = None
        for context_label in self._candidate_context_labels():
            for scope in self._candidate_scopes():
                try:
                    return (
                        self._unprotect(
                            payload,
                            purpose=purpose,
                            scope=scope,
                            context_label=context_label,
                        ),
                        scope,
                        context_label,
                    )
                except DataProtectionError as error:
                    last_error = error
        raise DataProtectionError(
            "Falha ao descriptografar os dados com o escopo ou contexto criptografico atual/legado."
        ) from last_error

    def _unprotect_software_using_candidates(
        self,
        payload: bytes,
        *,
        purpose: str,
    ) -> tuple[bytes, str, str]:
        """Desprotege blobs do envelope de software nos candidatos disponíveis."""
        last_error: Exception | None = None
        for context_label in self._candidate_context_labels():
            for scope in self._candidate_scopes():
                try:
                    return (
                        self._unprotect_with_software_envelope(
                            payload,
                            purpose=purpose,
                            scope=scope,
                            context_label=context_label,
                        ),
                        scope,
                        context_label,
                    )
                except DataProtectionError as error:
                    last_error = error
        raise DataProtectionError(
            "Falha ao descriptografar os dados com o escopo ou contexto criptografico atual/legado."
        ) from last_error

    def _candidate_scopes(self) -> tuple[str, ...]:
        """Retorna os escopos criptográficos aceitos para leitura."""
        scopes = [self.scope]
        for scope in self.legacy_scopes:
            if scope not in scopes:
                scopes.append(scope)
        return tuple(scopes)

    def _candidate_context_labels(self) -> tuple[str, ...]:
        """Retorna os contextos criptográficos aceitos para leitura."""
        contexts = [self.context_label]
        for context_label in self.legacy_context_labels:
            if context_label not in contexts:
                contexts.append(context_label)
        return tuple(contexts)

    def _entropy_bytes(self, purpose: str, *, context_label: str) -> bytes:
        """Deriva os bytes de entropia usados nas operações de proteção de dados."""
        base = f"{context_label.strip()}|{purpose.strip()}|{self.secret_key}".encode("utf-8")
        return hashlib.sha256(base).digest()

    def _protect_with_software_envelope(
        self,
        payload: bytes,
        *,
        purpose: str,
        scope: str,
        context_label: str,
    ) -> bytes:
        """Protege arquivos com um envelope autenticado quando o DPAPI não está disponível."""
        return protect_with_software_envelope(
            payload,
            purpose=purpose,
            scope=scope,
            context_label=context_label,
            secret_key=self.secret_key,
        )

    def _unprotect_with_software_envelope(
        self,
        payload: bytes,
        *,
        purpose: str,
        scope: str,
        context_label: str,
    ) -> bytes:
        """Desprotege arquivos gerados pelo envelope autenticado de software."""
        try:
            return unprotect_with_software_envelope(
                payload,
                purpose=purpose,
                scope=scope,
                context_label=context_label,
                secret_key=self.secret_key,
            )
        except ValueError as error:
            raise DataProtectionError(str(error)) from error

    @staticmethod
    def _blob_from_bytes(data: bytes) -> tuple[_DataBlob, object]:
        """Converte bytes em uma estrutura nativa compatível com o DPAPI."""
        if len(data) > 1048576:
            raise DataProtectionError("Entrada DPAPI acima do limite.")
        if not data:
            return _DataBlob(0, None), b""
        buffer = create_string_buffer(data, len(data))
        blob = _DataBlob(
            len(data),
            cast(buffer, POINTER(wintypes.BYTE)),
        )
        return blob, buffer

    @staticmethod
    def _bytes_from_blob(blob: _DataBlob) -> bytes:
        """Converte a estrutura nativa do DPAPI de volta para bytes."""
        if not blob.cbData:
            return b""
        if not blob.pbData or blob.cbData > 1048576:
            raise DataProtectionError("Saída DPAPI inválida.")
        return string_at(blob.pbData, blob.cbData)

    @classmethod
    def _consume_blob(cls, blob: _DataBlob) -> bytes:
        """Apenas para memória de saída alocada pelo Windows."""
        try:
            return cls._bytes_from_blob(blob)
        finally:
            cls._release_blob(blob)

    @staticmethod
    def _release_blob(blob: _DataBlob) -> None:
        if blob.pbData and 0 < blob.cbData <= 1048576:
            memset(blob.pbData, 0, blob.cbData)
        if blob.pbData:
            windll.kernel32.LocalFree(blob.pbData)
        blob.pbData = None
        blob.cbData = 0
