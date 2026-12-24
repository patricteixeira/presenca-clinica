from __future__ import annotations

import re
import unittest

from app.formatting import (
    format_date_pt_br,
    format_datetime_pt_br,
    normalize_birth_date_input,
)


class FormattingTests(unittest.TestCase):
    """Agrupa testes automatizados de formatting."""
    def test_birth_date_input_is_normalized_with_full_year_storage(self) -> None:
        """Valida a normalizacao da data de nascimento com armazenamento em ano completo."""
        self.assertEqual(normalize_birth_date_input("10/11/82"), "10/11/1982")
        self.assertEqual(normalize_birth_date_input("10/11/1982"), "10/11/1982")

    def test_display_uses_brazilian_short_date_and_24h_time(self) -> None:
        """Valida a exibição em data curta brasileira e horário de 24 horas."""
        self.assertEqual(format_date_pt_br("10/11/1982"), "10/11/82")
        self.assertEqual(format_datetime_pt_br("2026-04-02 17:08:59"), "02/04/26 17:08")
        self.assertRegex(
            format_datetime_pt_br("2026-04-02T20:08:59Z"),
            re.compile(r"^\d{2}/\d{2}/\d{2} \d{2}:\d{2}$"),
        )


if __name__ == "__main__":
    unittest.main()
