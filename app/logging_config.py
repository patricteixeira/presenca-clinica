"""Logging estruturado da aplicação.

Em produção emite uma linha JSON por registro (fácil de ingerir por coletores);
em desenvolvimento usa um formato legível por humanos. Cada requisição recebe um
``request_id`` propagado via :class:`contextvars.ContextVar`, de modo que qualquer
log emitido durante a requisição (acesso, erro, evento de domínio) possa ser
correlacionado — inclusive fora do contexto Flask.

Nunca registre credenciais ou PII aqui: o access log carrega apenas método, rota,
status, duração e identificadores numéricos (ver AuditMetadataSanitizer para eventos
de domínio).
"""

from __future__ import annotations

import json
import logging
import sys
import uuid
from contextvars import ContextVar

__all__ = [
    "LOGGER_NAMESPACE",
    "APP_LOGGER_NAME",
    "ACCESS_LOGGER_NAME",
    "JsonLogFormatter",
    "configure_logging",
    "new_request_id",
    "set_request_id",
    "get_request_id",
]

LOGGER_NAMESPACE = "biometria"
APP_LOGGER_NAME = "presenca_clinica.app"
ACCESS_LOGGER_NAME = "presenca_clinica.access"

# Marca os handlers que nós instalamos, para tornar configure_logging idempotente
# sem remover handlers de terceiros (ex.: capturadores de teste).
_HANDLER_TAG = "_presenca_clinica_managed_handler"

_request_id_var: ContextVar[str] = ContextVar("presenca_clinica_request_id", default="")

# Atributos padrão de um LogRecord; tudo que estiver fora disso é tratado como
# campo "extra" e anexado ao JSON. Capturamos dinamicamente para resistir a
# mudanças entre versões do Python.
_STANDARD_RECORD_ATTRS = frozenset(
    vars(logging.LogRecord("", 0, "", 0, "", (), None)).keys()
) | {"message", "asctime", "taskName", "request_id"}


def new_request_id() -> str:
    """Gera um identificador de requisição hexadecimal único."""
    return uuid.uuid4().hex


def set_request_id(value: str) -> None:
    """Associa o request_id corrente ao contexto de execução."""
    _request_id_var.set(value)


def get_request_id() -> str:
    """Recupera o request_id corrente (string vazia fora de uma requisição)."""
    return _request_id_var.get()


class JsonLogFormatter(logging.Formatter):
    """Serializa cada registro como uma única linha JSON."""

    def format(self, record: logging.LogRecord) -> str:
        """Converte o registro em JSON, anexando request_id e campos extras."""
        payload: dict[str, object] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = getattr(record, "request_id", "") or get_request_id()
        if request_id:
            payload["request_id"] = request_id
        for key, value in record.__dict__.items():
            if key not in _STANDARD_RECORD_ATTRS:
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def _remove_managed_handlers(logger: logging.Logger) -> None:
    for handler in [h for h in logger.handlers if getattr(h, _HANDLER_TAG, False)]:
        logger.removeHandler(handler)


def configure_logging(*, app_env: str, enable_access_logs: bool) -> None:
    """Configura o logger ``biometria`` (JSON em produção, legível fora dela).

    Idempotente: chamadas repetidas substituem o handler gerenciado em vez de
    acumular duplicatas. O access log só sobe a INFO quando habilitado.
    """
    logger = logging.getLogger(LOGGER_NAMESPACE)
    _remove_managed_handlers(logger)

    handler = logging.StreamHandler(sys.stdout)
    setattr(handler, _HANDLER_TAG, True)
    if app_env == "production":
        handler.setFormatter(JsonLogFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    # Não propaga para o root: evita logs duplicados se a aplicação hospedeira
    # também tiver um handler no root.
    logger.propagate = False

    access_logger = logging.getLogger(ACCESS_LOGGER_NAME)
    access_logger.setLevel(logging.INFO if enable_access_logs else logging.WARNING)
