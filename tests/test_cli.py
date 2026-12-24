from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path


class CommandLineTests(unittest.TestCase):
    """Valida que a CLI não inicia servidor quando só deve responder argumentos."""

    def setUp(self) -> None:
        self.project_root = Path(__file__).resolve().parents[1]

    def run_main(self, *args: str) -> subprocess.CompletedProcess[str]:
        """Executa main.py com timeout para capturar regressões de processo preso."""
        return subprocess.run(
            [sys.executable, "main.py", *args],
            cwd=self.project_root,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )

    def test_help_exits_without_starting_server(self) -> None:
        result = self.run_main("--help")

        self.assertEqual(result.returncode, 0)
        self.assertIn("usage:", result.stdout)
        self.assertIn("Presença Clínica", result.stdout)

    def test_unknown_argument_exits_without_starting_server(self) -> None:
        result = self.run_main("--nao-existe")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unrecognized arguments", result.stderr)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
