"""Testes do módulo de logging estruturado (app/logging_config.py)."""

from __future__ import annotations

import json
import logging
import unittest

from app.logging_config import (
    ACCESS_LOGGER_NAME,
    LOGGER_NAMESPACE,
    JsonLogFormatter,
    configure_logging,
    new_request_id,
    set_request_id,
)


class JsonLogFormatterTests(unittest.TestCase):
    """A formatação JSON precisa emitir uma linha por registro com campos previsíveis."""

    def tearDown(self) -> None:
        set_request_id("")

    def test_formats_record_as_json_with_core_fields(self) -> None:
        formatter = JsonLogFormatter()
        record = logging.LogRecord(
            "presenca_clinica.app", logging.INFO, __file__, 10, "ola %s", ("mundo",), None
        )
        payload = json.loads(formatter.format(record))
        self.assertEqual(payload["level"], "INFO")
        self.assertEqual(payload["logger"], "presenca_clinica.app")
        self.assertEqual(payload["message"], "ola mundo")
        self.assertIn("timestamp", payload)

    def test_includes_request_id_from_context(self) -> None:
        set_request_id("req-abc")
        formatter = JsonLogFormatter()
        record = logging.LogRecord("biometria", logging.INFO, __file__, 1, "x", (), None)
        payload = json.loads(formatter.format(record))
        self.assertEqual(payload["request_id"], "req-abc")

    def test_includes_extra_fields(self) -> None:
        formatter = JsonLogFormatter()
        record = logging.LogRecord(
            "presenca_clinica.access", logging.INFO, __file__, 1, "acesso", (), None
        )
        record.http_status = 200
        record.path = "/x"
        payload = json.loads(formatter.format(record))
        self.assertEqual(payload["http_status"], 200)
        self.assertEqual(payload["path"], "/x")

    def test_acceptance_log_scope(self) -> None:
        record = logging.LogRecord(ACCESS_LOGGER_NAME, logging.INFO, __file__, 1, "teste", (), None)
        record.extra_private = "restrito"
        record.exc_info = (ValueError, ValueError("restrito"), None)
        result = JsonLogFormatter().format(record)
        self.assertNotIn("restrito", result)
        self.assertTrue(ACCESS_LOGGER_NAME.startswith(LOGGER_NAMESPACE + "."))

    def test_serializes_exception_info(self) -> None:
        formatter = JsonLogFormatter()
        try:
            raise ValueError("falha")
        except ValueError:
            import sys

            record = logging.LogRecord(
                "biometria", logging.ERROR, __file__, 1, "erro", (), sys.exc_info()
            )
        payload = json.loads(formatter.format(record))
        self.assertIn("exception", payload)
        self.assertIn("ValueError", payload["exception"])


class ConfigureLoggingTests(unittest.TestCase):
    """configure_logging deve ser idempotente e escolher o formato conforme o ambiente."""

    def tearDown(self) -> None:
        logger = logging.getLogger(LOGGER_NAMESPACE)
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
        logger.setLevel(logging.NOTSET)
        logger.propagate = True
        logging.getLogger(ACCESS_LOGGER_NAME).setLevel(logging.NOTSET)

    def test_production_installs_single_json_handler_and_is_idempotent(self) -> None:
        configure_logging(app_env="production", enable_access_logs=True)
        logger = logging.getLogger(LOGGER_NAMESPACE)
        json_handlers = [h for h in logger.handlers if isinstance(h.formatter, JsonLogFormatter)]
        self.assertEqual(len(json_handlers), 1)

        configure_logging(app_env="production", enable_access_logs=True)
        json_handlers = [h for h in logger.handlers if isinstance(h.formatter, JsonLogFormatter)]
        self.assertEqual(len(json_handlers), 1, "configure_logging duplicou handlers")

    def test_development_uses_plaintext_formatter(self) -> None:
        configure_logging(app_env="development", enable_access_logs=False)
        logger = logging.getLogger(LOGGER_NAMESPACE)
        self.assertTrue(logger.handlers)
        self.assertFalse(
            any(isinstance(h.formatter, JsonLogFormatter) for h in logger.handlers)
        )

    def test_new_request_id_is_unique_hex(self) -> None:
        first, second = new_request_id(), new_request_id()
        self.assertNotEqual(first, second)
        int(first, 16)  # levanta ValueError se não for hexadecimal


if __name__ == "__main__":
    unittest.main()
