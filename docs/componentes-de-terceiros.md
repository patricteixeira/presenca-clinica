# Componentes de terceiros

As bibliotecas usadas por Presença Clínica têm licenças próprias.
A tabela corresponde às versões de `requirements.lock` e aponta para os
avisos originais distribuídos nos pacotes.

| Pacote Python | Versão | Licença declarada nos metadados | Avisos originais |
| --- | --- | --- | --- |
| blinker | 1.9.0 | MIT License | [LICENSE.txt](terceiros/licencas/blinker/LICENSE.txt) |
| cffi | 2.1.0 | MIT-0 | [LICENSE](terceiros/licencas/cffi/LICENSE) |
| click | 8.4.2 | BSD-3-Clause | [LICENSE.txt](terceiros/licencas/click/LICENSE.txt) |
| colorama | 0.4.6 | BSD License | [LICENSE.txt](terceiros/licencas/colorama/LICENSE.txt) |
| cryptography | 50.0.1 | Apache-2.0 OR BSD-3-Clause | [LICENSE](terceiros/licencas/cryptography/LICENSE), [LICENSE.APACHE](terceiros/licencas/cryptography/LICENSE.APACHE), [LICENSE.BSD](terceiros/licencas/cryptography/LICENSE.BSD) |
| Flask | 3.1.3 | BSD-3-Clause | [LICENSE.txt](terceiros/licencas/flask/LICENSE.txt) |
| itsdangerous | 2.2.0 | BSD License | [LICENSE.txt](terceiros/licencas/itsdangerous/LICENSE.txt) |
| Jinja2 | 3.1.6 | BSD License | [LICENSE.txt](terceiros/licencas/jinja2/LICENSE.txt) |
| MarkupSafe | 3.0.3 | BSD-3-Clause | [LICENSE.txt](terceiros/licencas/markupsafe/LICENSE.txt) |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | [LICENSE.txt](terceiros/licencas/numpy/LICENSE.txt) |
| psycopg | 3.3.4 | LGPL-3.0-only | [LICENSE.txt](terceiros/licencas/psycopg/LICENSE.txt) |
| psycopg-binary | 3.3.4 | LGPL-3.0-only | [LICENSE.txt](terceiros/licencas/psycopg-binary/LICENSE.txt) |
| psycopg-pool | 3.3.1 | LGPL-3.0-only | [LICENSE.txt](terceiros/licencas/psycopg-pool/LICENSE.txt) |
| pycparser | 3.0 | BSD-3-Clause | [LICENSE](terceiros/licencas/pycparser/LICENSE) |
| PyOTP | 2.10.0 | MIT | [LICENSE](terceiros/licencas/pyotp/LICENSE) |
| qrcode | 8.2 | BSD | [LICENSE](terceiros/licencas/qrcode/LICENSE) |
| simplejpeg | 1.10.1 | MIT | [LICENSE](terceiros/licencas/simplejpeg/LICENSE) |
| typing_extensions | 4.16.0 | PSF-2.0 | [LICENSE](terceiros/licencas/typing-extensions/LICENSE) |
| tzdata | 2026.3 | Apache-2.0 | [LICENSE](terceiros/licencas/tzdata/LICENSE), [LICENSE_APACHE](terceiros/licencas/tzdata/LICENSE_APACHE) |
| waitress | 3.0.2 | ZPL 2.1 | [LICENSE.txt](terceiros/licencas/waitress/LICENSE.txt) |
| Werkzeug | 3.1.9 | BSD-3-Clause | [LICENSE.txt](terceiros/licencas/werkzeug/LICENSE.txt) |

## Alcance e atualização

Esta lista cobre os 21 pacotes Python do lock de runtime. Não é inventário completo
da imagem Linux, bibliotecas nativas eventualmente embutidas nas wheels, navegador,
PostgreSQL instalado, drivers ou SDK do futuro leitor. Preserve os avisos também
distribuídos nesses componentes e confira as obrigações conforme a forma de
redistribuição. O nome de licença acima resume os metadados; o texto aplicável
acompanha cada componente.

As ferramentas de `requirements-dev.txt` são usadas no desenvolvimento.

A interface usa as famílias **Synapsis** e **Merchant** (Merchant Typeface)
quando já instaladas no dispositivo que exibe a página. Os arquivos das fontes
não acompanham o projeto. Em outros dispositivos, o navegador seleciona as
alternativas do sistema definidas na folha de estilos.

Ao mudar `requirements.lock`, confira a versão instalada com `python -m pip show
NOME_DO_PACOTE` e os arquivos de licença em seu diretório `*.dist-info`. Atualize
esta tabela e as cópias de avisos correspondentes. O fornecedor do leitor deve
informar separadamente licenças de SDK, driver, conector e suas dependências.
