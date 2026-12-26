"""Testes arquiteturais: validam a estrutura alvo pós-migração Flask+Jinja.

Após o Dia 9 (remoção dos mixins) estes testes são guardiões permanentes da
arquitetura — nenhum mixin HTTP pode ser reintroduzido sem quebrá-los.
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1] / "app"


class ArchitectureTargetTests(unittest.TestCase):
    """Valida que a camada web foi totalmente migrada para Flask + Jinja."""

    def test_flow_shared_web_controls(self):
        from app import web_render
        from app.blueprints import admin, auth, operations
        for module in (admin, auth, operations):
            self.assertIs(module.html_response, web_render.html_response)
            self.assertIs(module.redirect_response, web_render.redirect_response)
        for name in ("require_permission", "require_csrf_from_form", "require_recent_reauth_or_redirect"):
            self.assertIs(getattr(admin, name), getattr(operations, name))

    def test_app_does_not_inherit_web_mixins(self) -> None:
        """PresencaClinicaWebApp não herda nenhuma classe *Mixin."""
        from app.web import PresencaClinicaWebApp

        mixin_bases = [
            cls
            for cls in PresencaClinicaWebApp.__mro__
            if "Mixin" in cls.__name__ and cls is not object
        ]
        self.assertEqual(
            mixin_bases,
            [],
            f"PresencaClinicaWebApp ainda herda {len(mixin_bases)} mixin(s): "
            + ", ".join(c.__name__ for c in mixin_bases),
        )

    def test_web_py_does_not_import_any_web_mixin(self) -> None:
        """app/web.py não importa nenhuma classe *Mixin.

        Na arquitetura alvo, app/web.py é um adapter WSGI fino que cria o
        Flask app via factory — sem importar nenhum Web*Mixin.
        """
        web_py_source = (APP_DIR / "web.py").read_text(encoding="utf-8")
        tree = ast.parse(web_py_source)

        mixin_imports: list[str] = []
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for alias in node.names:
                full_name = alias.name or ""
                if "Mixin" in full_name or "Mixin" in (alias.asname or ""):
                    mixin_imports.append(full_name)

        self.assertEqual(
            mixin_imports,
            [],
            f"app/web.py ainda importa {len(mixin_imports)} mixin(s): {mixin_imports}",
        )

    def test_templates_directory_exists_with_core_jinja_files(self) -> None:
        """app/templates/ existe e contém os templates Jinja das páginas principais."""
        templates_dir = APP_DIR / "templates"
        self.assertTrue(
            templates_dir.is_dir(),
            "app/templates/ não existe — crie o diretório de templates Jinja.",
        )

        html_files = list(templates_dir.rglob("*.html"))
        self.assertGreater(
            len(html_files),
            0,
            "Nenhum template .html encontrado em app/templates/.",
        )

        # Nomes-base esperados (login.html vive em auth/, a listagem em patients/list.html).
        core_templates = {
            "layout.html",
            "login.html",
            "dashboard.html",
            "list.html",
            "attendance.html",
            "records.html",
            "users.html",
            "audit.html",
            "error.html",
        }
        found_names = {f.name for f in html_files}
        missing = core_templates - found_names
        self.assertEqual(
            missing,
            set(),
            f"Templates obrigatórios ausentes em app/templates/: {missing}",
        )


if __name__ == "__main__":
    unittest.main()
