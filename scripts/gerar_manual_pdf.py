"""Gera uma cópia local em PDF dos capítulos de docs/manutencao/.

Execute python scripts/gerar_manual_pdf.py [--saida CAMINHO] [--manter-html].
Instale as dependências de requirements-dev.txt e um dos navegadores
compatíveis com os canais definidos em BROWSER_CHANNELS.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

MANUAL_DIR = ROOT_DIR / "docs" / "manutencao"
DEFAULT_OUTPUT = MANUAL_DIR / "manual-de-manutencao.pdf"

# Ordem de leitura: o indice primeiro, depois os capitulos por prefixo numerico.
INDEX_FILE = "README.md"
CHAPTER_PATTERN = re.compile(r"^\d{2}-.+\.md$")

# Canais do Chromium do sistema, na ordem de preferencia.
BROWSER_CHANNELS = ("chrome", "msedge")

PRINT_CSS = """
@page {
    size: A4;
    margin: 18mm 16mm 20mm 16mm;
}

:root {
    --tinta: #1a1a1a;
    --tinta-fraca: #555;
    --regua: #c8c8c8;
    --fundo-codigo: #f5f5f5;
    --destaque: #0b4f6c;
}

* { box-sizing: border-box; }

body {
    font-family: Georgia, "Times New Roman", serif;
    font-size: 10.5pt;
    line-height: 1.55;
    color: var(--tinta);
    margin: 0;
}

/* ---------- Capa ---------- */

.capa {
    page-break-after: always;
    text-align: center;
    padding-top: 62mm;
}

.capa .titulo {
    font-size: 30pt;
    font-weight: normal;
    letter-spacing: 0.02em;
    margin: 0 0 6mm 0;
}

.capa .subtitulo {
    font-size: 13pt;
    color: var(--tinta-fraca);
    margin: 0 0 22mm 0;
}

.capa .regua {
    width: 42mm;
    height: 2px;
    background: var(--destaque);
    margin: 0 auto 22mm auto;
}

.capa .meta {
    font-size: 10pt;
    color: var(--tinta-fraca);
    line-height: 1.9;
}

.capa .aviso {
    margin: 26mm auto 0 auto;
    max-width: 118mm;
    font-size: 9pt;
    color: var(--tinta-fraca);
    border-top: 1px solid var(--regua);
    padding-top: 5mm;
    text-align: left;
}

/* ---------- Corpo ---------- */

h1 {
    font-size: 19pt;
    font-weight: normal;
    color: var(--destaque);
    border-bottom: 1.5px solid var(--destaque);
    padding-bottom: 2mm;
    margin: 0 0 6mm 0;
    page-break-before: always;
    page-break-after: avoid;
}

/* O primeiro h1 depois da capa nao precisa forcar quebra (a capa ja quebrou). */
.capa + h1 { page-break-before: avoid; }

h2 {
    font-size: 14pt;
    font-weight: bold;
    margin: 8mm 0 3mm 0;
    page-break-after: avoid;
}

h3 {
    font-size: 11.5pt;
    font-weight: bold;
    margin: 6mm 0 2mm 0;
    page-break-after: avoid;
}

h4 { font-size: 10.5pt; margin: 4mm 0 2mm 0; page-break-after: avoid; }

p { margin: 0 0 3mm 0; orphans: 3; widows: 3; }

a { color: var(--destaque); text-decoration: none; }

strong { font-weight: bold; }

ul, ol { margin: 0 0 3mm 0; padding-left: 7mm; }
li { margin-bottom: 1.2mm; }

/* ---------- Codigo ---------- */

code {
    font-family: "Cascadia Mono", Consolas, "Courier New", monospace;
    font-size: 8.8pt;
    background: var(--fundo-codigo);
    padding: 0.4mm 1mm;
    border-radius: 2px;
}

pre {
    font-family: "Cascadia Mono", Consolas, "Courier New", monospace;
    font-size: 8.5pt;
    line-height: 1.4;
    background: var(--fundo-codigo);
    border-left: 3px solid var(--destaque);
    padding: 3mm 4mm;
    margin: 0 0 4mm 0;
    overflow-x: auto;
    white-space: pre-wrap;
    word-break: break-word;
    page-break-inside: avoid;
}

pre code { background: none; padding: 0; font-size: inherit; }

/* ---------- Tabelas ---------- */

table {
    border-collapse: collapse;
    width: 100%;
    margin: 0 0 4mm 0;
    font-size: 9pt;
    page-break-inside: avoid;
}

th, td {
    border: 1px solid var(--regua);
    padding: 1.6mm 2.4mm;
    text-align: left;
    vertical-align: top;
}

th { background: #eef2f4; font-weight: bold; }

/* ---------- Citacoes e selos ---------- */

blockquote {
    margin: 0 0 4mm 0;
    padding: 2.5mm 4mm;
    border-left: 3px solid #b8860b;
    background: #fdf9ef;
    page-break-inside: avoid;
}

blockquote p:last-child { margin-bottom: 0; }

hr {
    border: none;
    border-top: 1px solid var(--regua);
    margin: 6mm 0;
}

img { max-width: 100%; }
"""

FOOTER_TEMPLATE = (
    '<div style="font-size:7.5pt;width:100%;padding:0 16mm;color:#666;'
    'font-family:Georgia,serif;display:flex;justify-content:space-between;">'
    "<span>Presença Clínica &mdash; Manual de manuten&ccedil;&atilde;o</span>"
    '<span><span class="pageNumber"></span> / <span class="totalPages"></span></span>'
    "</div>"
)


def coletar_arquivos(manual_dir: Path) -> list[Path]:
    """Devolve o indice e os capitulos em ordem de leitura."""
    if not manual_dir.is_dir():
        raise SystemExit(f"Diretorio nao encontrado: {manual_dir}")
    indice = manual_dir / INDEX_FILE
    if not indice.is_file():
        raise SystemExit(f"Indice nao encontrado: {indice}")
    capitulos = sorted(
        caminho
        for caminho in manual_dir.glob("*.md")
        if CHAPTER_PATTERN.match(caminho.name)
    )
    if not capitulos:
        raise SystemExit(f"Nenhum capitulo NN-*.md encontrado em {manual_dir}")
    return [indice, *capitulos]


def _remover_links_internos(markdown_text: str) -> str:
    """Converte links para outros arquivos .md em texto simples.

    No PDF consolidado um link para `05-dados-e-persistencia.md` nao resolve para
    lugar nenhum. O rotulo do link e mantido; o destino e descartado.
    """
    padrao = re.compile(r"\[([^\]]+)\]\((?!https?://)[^)]*?\.md(?:#[^)]*)?\)")
    return padrao.sub(r"\1", markdown_text)


def _converter_checklists(markdown_text: str) -> str:
    """Troca as caixas de tarefa do GitHub por glifos.

    O pacote `markdown` nao implementa task lists do GFM, entao `- [ ] item` sairia
    com os colchetes literais no PDF. Substituir por caixas Unicode mantem o visual de
    checklist sem acrescentar dependencia so para isso.
    """
    marcada = re.compile(r"^(\s*[-*]\s+)\[[xX]\]\s+", re.MULTILINE)
    vazia = re.compile(r"^(\s*[-*]\s+)\[ \]\s+", re.MULTILINE)
    return vazia.sub(r"\1☐ ", marcada.sub(r"\1☑ ", markdown_text))


def montar_html(arquivos: list[Path]) -> str:
    """Concatena os arquivos e devolve o documento HTML completo."""
    try:
        import markdown
    except ImportError:  # pragma: no cover - dependencia de desenvolvimento
        raise SystemExit(
            "O pacote 'markdown' nao esta instalado. Rode: "
            "pip install -r requirements-dev.txt"
        )

    partes: list[str] = []
    for caminho in arquivos:
        bruto = caminho.read_text(encoding="utf-8")
        texto = _converter_checklists(_remover_links_internos(bruto))
        partes.append(
            markdown.markdown(
                texto,
                extensions=["tables", "fenced_code", "attr_list", "sane_lists"],
            )
        )

    capa = """
<section class="capa">
  <h1 class="titulo">Manual de manuten&ccedil;&atilde;o</h1>
  <p class="subtitulo">Presença Clínica &mdash; sistema de registro biom&eacute;trico
     e controle de presen&ccedil;a</p>
  <div class="regua"></div>
  <p class="meta">
    Vers&atilde;o consolidada a partir de <code>docs/manutencao/</code>
  </p>
  <p class="aviso">
    Este PDF &eacute; um artefato <strong>derivado</strong>. A fonte da verdade s&atilde;o
    os arquivos Markdown em <code>docs/manutencao/</code>, versionados no
    reposit&oacute;rio. N&atilde;o edite este arquivo: altere o Markdown e regenere com
    <code>python scripts/gerar_manual_pdf.py</code>.
  </p>
</section>
"""

    corpo = capa + "\n".join(partes)
    return (
        '<!doctype html>\n<html lang="pt-BR">\n<head>\n'
        '<meta charset="utf-8">\n'
        "<title>Manual de manutenção - Presença Clínica</title>\n"
        f"<style>{PRINT_CSS}</style>\n"
        f"</head>\n<body>\n{corpo}\n</body>\n</html>\n"
    )


def renderizar_pdf(html_path: Path, pdf_path: Path) -> str:
    """Renderiza o HTML em PDF pelo Chromium do sistema. Devolve o canal usado."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:  # pragma: no cover - dependencia de desenvolvimento
        raise SystemExit(
            "O pacote 'playwright' nao esta instalado. Rode: "
            "pip install -r requirements-dev.txt"
        )

    ultimo_erro: Exception | None = None
    for canal in BROWSER_CHANNELS:
        try:
            with sync_playwright() as p:
                navegador = p.chromium.launch(channel=canal)
                pagina = navegador.new_page()
                pagina.goto(html_path.as_uri(), wait_until="load")
                pagina.pdf(
                    path=str(pdf_path),
                    format="A4",
                    print_background=True,
                    display_header_footer=True,
                    header_template="<div></div>",
                    footer_template=FOOTER_TEMPLATE,
                    margin={
                        "top": "16mm",
                        "bottom": "18mm",
                        "left": "0mm",
                        "right": "0mm",
                    },
                )
                navegador.close()
            return canal
        except Exception as erro:  # noqa: BLE001 - queremos tentar o proximo canal
            ultimo_erro = erro

    raise SystemExit(
        "Nenhum navegador Chromium do sistema pode ser usado "
        f"(tentados: {', '.join(BROWSER_CHANNELS)}). Ultimo erro: {ultimo_erro}"
    )


def main() -> int:
    """Ponto de entrada da geracao do PDF."""
    parser = argparse.ArgumentParser(
        description="Gera o PDF consolidado do manual de manutencao."
    )
    parser.add_argument(
        "--saida",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Caminho do PDF de saida (padrao: {DEFAULT_OUTPUT}).",
    )
    parser.add_argument(
        "--manter-html",
        action="store_true",
        help="Mantem o HTML intermediario ao lado do PDF, util para depurar o estilo.",
    )
    argumentos = parser.parse_args()

    arquivos = coletar_arquivos(MANUAL_DIR)
    print(f"Arquivos consolidados ({len(arquivos)}):")
    for caminho in arquivos:
        linhas = caminho.read_text(encoding="utf-8").count("\n") + 1
        print(f"  - {caminho.name:34s} {linhas:5d} linhas")

    html = montar_html(arquivos)
    saida: Path = argumentos.saida
    saida.parent.mkdir(parents=True, exist_ok=True)
    html_path = saida.with_suffix(".html")
    html_path.write_text(html, encoding="utf-8")

    canal = renderizar_pdf(html_path, saida)

    if not argumentos.manter_html:
        html_path.unlink(missing_ok=True)

    tamanho_kb = saida.stat().st_size / 1024
    print(f"\nPDF gerado: {saida}")
    print(f"  navegador: {canal}")
    print(f"  tamanho:   {tamanho_kb:.0f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
