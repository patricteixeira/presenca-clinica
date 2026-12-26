from __future__ import annotations

import base64
import hashlib
import hmac
import importlib
import inspect
import os
from pathlib import Path
import re
from importlib.machinery import PathFinder
import json
import secrets
from dataclasses import asdict, dataclass
from typing import Protocol

from app import config
from app.config import APP_BIOMETRIC_PROVIDER
from app.services.auth_common import _as_timestamp


@dataclass(slots=True, repr=False)
class BiometricTemplate:
    """Representa o modelo biométrico trocado entre os serviços."""
    provider: str
    algorithm: str
    iterations: int
    salt: str
    digest: str
    enrolled_at: str

    def to_json(self) -> str:
        """Converte a estrutura atual para JSON."""
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, payload: str) -> "BiometricTemplate":
        """Reconstroi a estrutura a partir de JSON."""
        return cls(**json.loads(payload))


@dataclass(slots=True)
class BiometricVerification:
    """Representa o resultado de verificação biométrica trocado entre os serviços."""
    matched: bool
    score: float
    provider: str
    # Distingue "a digital não bateu" de "o leitor não respondeu". O contrato proíbe
    # `verify` de levantar exceção (ver docs/integracao-biometrica.md, seção 4.4), então
    # sem este campo uma falha de hardware chega à recepção com a mesma mensagem de um
    # dedo errado — e o operador tenta indefinidamente sem saber que o sensor morreu.
    # O padrão True mantém retrocompatibilidade com conectores que ignoram o campo.
    device_available: bool = True


class BiometricDeviceUnavailableError(ValueError):
    """Leitor biométrico indisponível — falha de hardware, não de digital recusada.

    Herda de ``ValueError`` de propósito: as rotas já tratam falha de registro com
    ``except ValueError`` e continuam funcionando sem alteração, mas quem quiser
    distinguir o caso de hardware (para auditar ou para exibir outra orientação ao
    operador) pode capturar este tipo especificamente.
    """


class BiometricProvider(Protocol):
    """Define o contrato de integração para biometria.

    Um conector pode expor, adicionalmente, um método **opcional**
    ``self_test() -> bool`` que sonda o dispositivo sem consumir uma captura. Quando
    presente, é usado por ``probe_biometric_provider`` e reportado em ``/readyz``.
    Não faz parte do Protocol para não quebrar conectores que não o implementam.
    """
    provider_name: str

    def enroll(self, sample: str) -> BiometricTemplate:
        """Define o contrato de matrícula biométrica."""
        ...

    def verify(
        self,
        sample: str,
        template: BiometricTemplate,
    ) -> BiometricVerification:
        """Define o contrato de verificação biométrica."""
        ...


class MockBiometricProvider:
    """Implementa o provedor biométrico simulado usado pela demonstração."""
    provider_name = "mock-token"
    algorithm = "pbkdf2_sha256"
    iterations = 120_000
    min_iterations = 100_000
    max_iterations = 1_200_000

    def enroll(self, sample: str) -> BiometricTemplate:
        """Executa a matrícula biométrica."""
        normalized = self._normalize(sample)
        if len(normalized) < 4:
            raise ValueError(
                "A amostra biométrica simulada deve possuir ao menos 4 caracteres."
            )

        salt_bytes = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            normalized.encode("utf-8"),
            salt_bytes,
            self.iterations,
        )
        return BiometricTemplate(
            provider=self.provider_name,
            algorithm=self.algorithm,
            iterations=self.iterations,
            salt=base64.b64encode(salt_bytes).decode("utf-8"),
            digest=base64.b64encode(digest).decode("utf-8"),
            enrolled_at=_as_timestamp(),
        )

    def verify(
        self,
        sample: str,
        template: BiometricTemplate,
    ) -> BiometricVerification:
        """Executa a verificação biométrica."""
        normalized = self._normalize(sample)
        if not normalized:
            return BiometricVerification(
                matched=False,
                score=0.0,
                provider=self.provider_name,
            )
        try:
            iterations = int(template.iterations)
        except (TypeError, ValueError):
            return BiometricVerification(
                matched=False,
                score=0.0,
                provider=self.provider_name,
            )
        if iterations < self.min_iterations or iterations > self.max_iterations:
            return BiometricVerification(
                matched=False,
                score=0.0,
                provider=self.provider_name,
            )

        salt_bytes = base64.b64decode(template.salt.encode("utf-8"))
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            normalized.encode("utf-8"),
            salt_bytes,
            iterations,
        )
        digest_base64 = base64.b64encode(digest).decode("utf-8")
        matched = hmac.compare_digest(digest_base64, template.digest)
        return BiometricVerification(
            matched=matched,
            score=1.0 if matched else 0.0,
            provider=template.provider,
        )

    @staticmethod
    def _normalize(sample: str) -> str:
        """Normaliza a amostra biométrica recebida da interface."""
        return sample.strip()


def _approved_adapter(module_name: str, class_name: str) -> Path:
    """O adaptador instalado deve ser um módulo simples, sem importar pacotes pais."""
    expected = os.getenv("APP_BIOMETRIC_PROVIDER_SHA256", "").lower()
    if not module_name.isidentifier() or not class_name.isidentifier() or not re.fullmatch("[a-f0-9]{64}", expected):
        raise RuntimeError("Defina o módulo simples e o resumo do adaptador homologado.")
    spec = PathFinder.find_spec(module_name)
    if not spec or not spec.origin or spec.submodule_search_locations is not None:
        raise RuntimeError("O adaptador precisa de um arquivo de origem verificável.")
    path = Path(spec.origin)
    if path.suffix != ".py" or path.is_symlink() or not path.is_file():
        raise RuntimeError("Origem inválida para o adaptador.")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != expected:
        raise RuntimeError("Versão do adaptador não autorizada.")
    return path.resolve()


def resolve_biometric_provider(spec: str | None = None) -> BiometricProvider:
    """Instancia o provider biométrico configurado em APP_BIOMETRIC_PROVIDER.

    Este é o ponto de integração do hardware real: o integrador implementa uma
    classe cumprindo o Protocol ``BiometricProvider`` (``enroll``, ``verify``,
    ``provider_name``), a empacota junto da aplicação e aponta a variável de
    ambiente para ela — sem editar código do sistema.

    Formato do spec: ``"modulo:Classe"`` (ex.: ``integracao.leitor:LeitorUSB``).
    Vazio → ``MockBiometricProvider`` (demonstração; recusado em produção sem
    ``APP_ALLOW_MOCK_BIOMETRICS=true``, ver ``ensure_biometric_provider_allowed``).
    """
    # Lê a configuração em tempo de chamada (e não como default de argumento)
    # para permitir override/patch do módulo em testes e reconfiguração.
    configured = APP_BIOMETRIC_PROVIDER if spec is None else spec
    clean_spec = (configured or "").strip()
    if not clean_spec:
        return MockBiometricProvider()
    module_name, separator, class_name = clean_spec.partition(":")
    if not separator or not module_name or not class_name:
        raise RuntimeError(
            f"APP_BIOMETRIC_PROVIDER='{clean_spec}' inválido: use o formato "
            "'modulo:Classe' (ex.: 'integracao.leitor:LeitorExemplo')."
        )
    approved = _approved_adapter(module_name, class_name) if config.APP_ENV == "production" else None
    try:
        module = importlib.import_module(module_name)
    except ImportError as error:
        raise RuntimeError(
            f"APP_BIOMETRIC_PROVIDER aponta para módulo não importável "
            f"'{module_name}': {error}"
        ) from error
    if approved and (not module.__file__ or Path(module.__file__).resolve() != approved):
        raise RuntimeError("Origem do conector não confere com a autorização.")
    provider_class = getattr(module, class_name, None)
    if provider_class is None:
        raise RuntimeError(
            f"APP_BIOMETRIC_PROVIDER: a classe '{class_name}' não existe em "
            f"'{module_name}'."
        )
    # Valida o contrato ANTES de usar: falhar no boot com mensagem clara é
    # melhor do que um AttributeError no meio de um cadastro de paciente.
    missing = [
        attribute
        for attribute in ("provider_name", "enroll", "verify")
        if not hasattr(provider_class, attribute)
    ]
    if missing:
        raise RuntimeError(
            f"APP_BIOMETRIC_PROVIDER: '{clean_spec}' não cumpre o contrato "
            f"BiometricProvider — faltam: {', '.join(missing)}."
        )
    _ensure_no_argument_constructor(provider_class, spec=clean_spec)
    provider = provider_class()
    _ensure_method_signatures(provider, spec=clean_spec)
    _ensure_provider_name(provider, spec=clean_spec)
    return provider


# Template descartável usado apenas para conferir a assinatura de `verify` no boot.
# Nunca é entregue a um conector para verificação real.
_SIGNATURE_PROBE_TEMPLATE = BiometricTemplate(
    provider="", algorithm="", iterations=0, salt="", digest="", enrolled_at=""
)


def _ensure_no_argument_constructor(provider_class: type, *, spec: str) -> None:
    """Recusa conector cujo construtor exige argumentos que o sistema não tem como passar."""
    try:
        signature = inspect.signature(provider_class)
    except (TypeError, ValueError):  # pragma: no cover - classes exóticas/builtins
        return
    try:
        signature.bind()
    except TypeError as error:
        raise RuntimeError(
            f"APP_BIOMETRIC_PROVIDER: '{spec}' tem construtor com argumentos "
            f"obrigatórios {signature} — o sistema instancia o conector sem argumentos. "
            "Leia a configuração de variáveis de ambiente dentro do __init__ "
            "(docs/integracao-biometrica.md, seção 4.1)."
        ) from error


def _ensure_method_signatures(provider: object, *, spec: str) -> None:
    """Confere que `enroll` e `verify` aceitam exatamente os argumentos que o sistema passa.

    A checagem por ``hasattr`` sozinha aprovava conectores com assinatura incompatível
    (por exemplo ``enroll(self, sample, limiar)``): o boot passava e a falha só aparecia
    no cadastro do primeiro paciente, com um TypeError sem contexto.
    """
    esperado = (
        ("enroll", ("amostra",), "enroll(self, sample: str) -> BiometricTemplate"),
        (
            "verify",
            ("amostra", _SIGNATURE_PROBE_TEMPLATE),
            "verify(self, sample: str, template: BiometricTemplate) -> BiometricVerification",
        ),
    )
    for nome, argumentos, forma in esperado:
        metodo = getattr(provider, nome)
        if not callable(metodo):
            raise RuntimeError(
                f"APP_BIOMETRIC_PROVIDER: '{spec}' expõe '{nome}', mas não é chamável. "
                f"A forma esperada é: {forma}"
            )
        try:
            inspect.signature(metodo).bind(*argumentos)
        except TypeError as error:
            raise RuntimeError(
                f"APP_BIOMETRIC_PROVIDER: '{spec}' tem '{nome}' com assinatura "
                f"incompatível ({error}). A forma esperada é: {forma}"
            ) from error
        except ValueError:  # pragma: no cover - callables sem assinatura introspectável
            continue


def _ensure_provider_name(provider: object, *, spec: str) -> None:
    """Recusa `provider_name` vazio — ele identifica o template gravado no banco.

    Sem um nome estável, `verify` não consegue recusar templates gerados por outro
    provider (tipicamente os `mock-token` da fase de demonstração), e o comprovante de
    presença sai sem identificar o modo biométrico usado.
    """
    nome = getattr(provider, "provider_name", "")
    if not isinstance(nome, str) or not nome.strip():
        raise RuntimeError(
            f"APP_BIOMETRIC_PROVIDER: '{spec}' precisa de um 'provider_name' não vazio — "
            "ele identifica os templates gravados e aparece no comprovante de presença."
        )


def probe_biometric_provider(provider: object) -> tuple[str, str]:
    """Sonda o leitor pelo método opcional ``self_test()``. Devolve (estado, detalhe).

    Estados: ``"ok"``, ``"indisponivel"`` ou ``"nao-suportado"`` (o conector não
    implementa ``self_test``, o que **não** é falha — é o caso do provedor simulado).

    Nunca propaga exceção: um SDK que estoura na sondagem não pode derrubar a sonda de
    prontidão da aplicação inteira.
    """
    self_test = getattr(provider, "self_test", None)
    if not callable(self_test):
        return ("nao-suportado", "O conector não implementa self_test().")
    try:
        disponivel = bool(self_test())
    except Exception as error:  # noqa: BLE001 - SDK de terceiro pode levantar qualquer coisa
        return ("indisponivel", f"{type(error).__name__}: {error}")
    if disponivel:
        return ("ok", "")
    return ("indisponivel", "self_test() devolveu falso.")


def ensure_biometric_provider_allowed(
    provider: BiometricProvider,
    *,
    app_env: str,
    allow_mock: bool = False,
) -> None:
    """Recusa o provedor simulado em produção, salvo override explícito.

    Em ``app_env == "production"`` com ``MockBiometricProvider`` a aplicação se recusa
    a subir, porque o mock compara um token de texto e não faz verificação biométrica
    real. ``allow_mock=True`` (vindo de ``APP_ALLOW_MOCK_BIOMETRICS``) libera o uso para
    demonstrações institucionais conscientes do risco.
    """
    if app_env != "production" or not isinstance(provider, MockBiometricProvider):
        return
    if allow_mock:
        return
    raise RuntimeError(
        "MockBiometricProvider não é aceito em produção; injete um BiometricProvider real "
        "ou defina APP_ALLOW_MOCK_BIOMETRICS=true para uma demonstração consciente."
    )
