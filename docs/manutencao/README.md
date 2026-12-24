# Manual de manutenção — Presença Clínica

Este conjunto existe para uma pessoa que **não escreveu este código** conseguir
mudá-lo com segurança. Não é uma descrição do sistema — é um manual de intervenção.

Se você quer apenas *usar* o sistema (cadastrar paciente, registrar presença, criar
usuário), o documento certo é [`docs/manual-do-operador.md`](../manual-do-operador.md).
Este aqui é sobre mexer no código.

---

## Como usar este conjunto

O manual tem **três camadas de profundidade**. Não leia tudo em ordem: escolha a
trilha do seu caso.

### Trilha A — "Sou de TI, mas nunca trabalhei com Python/Flask"

Leia na ordem. A camada 1 existe exatamente para você e assume apenas que você já
programou em alguma linguagem e conhece banco de dados relacional.

1. [`01-fundamentos.md`](01-fundamentos.md) — o stack explicado do zero
2. [`02-stack-e-porques.md`](02-stack-e-porques.md) — por que cada peça foi escolhida
3. [`03-anatomia-do-codigo.md`](03-anatomia-do-codigo.md) — onde mora cada coisa
4. [`06-receitas-de-manutencao.md`](06-receitas-de-manutencao.md) — sua primeira alteração
5. [`07-testes-e-gate.md`](07-testes-e-gate.md) — como provar que não quebrou nada

Depois, conforme a necessidade: [`04-seguranca.md`](04-seguranca.md) antes de tocar
em qualquer coisa de autenticação, [`05-dados-e-persistencia.md`](05-dados-e-persistencia.md)
antes de tocar no banco.

### Trilha B — "Sou desenvolvedor Python, só não conheço este projeto"

Pule o `01`. Comece em [`02-stack-e-porques.md`](02-stack-e-porques.md) — ele explica
as decisões que parecem estranhas à primeira vista e não são. Depois `03`, `04` e `05`
na ordem, e leia [`08-depuracao-e-armadilhas.md`](08-depuracao-e-armadilhas.md)
**antes** da sua primeira alteração, não depois de perder duas horas.

### Trilha C — "Preciso entender por que foi feito assim"

Vá direto a [`09-historico-de-decisoes.md`](09-historico-de-decisoes.md). Ele registra
as decisões arquiteturais, as alternativas que foram consideradas e descartadas, e o
motivo. Os boxes de decisão espalhados pelos outros arquivos complementam.

---

## Índice

| Arquivo | Camada | O que responde |
|---|---|---|
| [`01-fundamentos.md`](01-fundamentos.md) | 1 | O que é WSGI, Flask, blueprint, Jinja, psycopg, pool de conexões |
| [`02-stack-e-porques.md`](02-stack-e-porques.md) | 2 | Por que Flask e não Django; por que SQL cru e não ORM; por que Jinja e não SPA |
| [`03-anatomia-do-codigo.md`](03-anatomia-do-codigo.md) | 2 | O que cada um dos 46 módulos faz, como se usa, do que depende |
| [`04-seguranca.md`](04-seguranca.md) | 2 | Cada mecanismo de segurança e o ataque concreto que ele impede |
| [`05-dados-e-persistencia.md`](05-dados-e-persistencia.md) | 2 | Schema, migrações, cifra em repouso, índice cego, cadeia de auditoria |
| [`06-receitas-de-manutencao.md`](06-receitas-de-manutencao.md) | 2 | Passo a passo de alterações reais, com todos os arquivos a tocar |
| [`07-testes-e-gate.md`](07-testes-e-gate.md) | 2 | Como rodar, como escrever, o que bloqueia um merge |
| [`08-depuracao-e-armadilhas.md`](08-depuracao-e-armadilhas.md) | 2 | As pegadinhas conhecidas — leia antes de perder tempo com elas |
| [`09-historico-de-decisoes.md`](09-historico-de-decisoes.md) | 3 | Registro de decisões arquiteturais e alternativas rejeitadas |

---

## Convenções deste manual

### Referências a código

Símbolos são citados como `arquivo.py::simbolo` — por exemplo,
`app/services/biometric.py::resolve_biometric_provider`. **Não uso número de linha**,
porque linha muda a cada edição e uma referência errada é pior que nenhuma.

### O selo de racional inferido

Você pediu para entender *por que* cada escolha foi feita. Parte desse racional está
registrada em fonte primária: comentários no código com os códigos de auditoria,
[`docs/arquitetura.md`](../arquitetura.md) e as docstrings dos módulos. Onde há fonte,
ela é citada.

Parte **não está registrada em lugar nenhum**. Nesses casos o racional foi derivado
das restrições técnicas visíveis no código, e vem marcado assim:

> **Racional inferido** — não há registro histórico desta decisão. A explicação abaixo
> foi derivada do código e das restrições do projeto, não de documentação de época.

O selo existe porque racional inventado e apresentado como histórico é pior que uma
lacuna: você tomaria decisão apoiado em ficção.

### Códigos de achado de segurança

O código cita achados como `A-05`, `A-08`, `C-03`, `C-04`, `M-03`, `M-06`, `M-11`.
São identificadores das auditorias de segurança do projeto — `A` de alto, `C` de
crítico, `M` de médio.
Quando você encontrar um desses códigos num comentário, ele explica **por que aquele
trecho estranho existe** — geralmente é a correção de uma falha real.

---

## Documentos vizinhos (não duplicados aqui)

Este manual **referencia** em vez de repetir. Quando o tema for outro documento, o
texto aponta para lá:

| Tema | Documento |
|---|---|
| Uso da interface pela recepção | [`manual-do-operador.md`](../manual-do-operador.md) |
| Backup, chave, incidente, atualização | [`runbook-operacao.md`](../runbook-operacao.md) |
| Implantação em Linux/Docker | [`DEPLOY.md`](../../DEPLOY.md) |
| Implantação local em Windows | [`implantacao-local.md`](../implantacao-local.md) |
| Contrato do leitor biométrico real | [`integracao-biometrica.md`](../integracao-biometrica.md) |
| Visão geral da arquitetura | [`arquitetura.md`](../arquitetura.md) |
| Dados e privacidade | [`dados-e-privacidade.md`](../dados-e-privacidade.md) |

## Versão local em PDF

Com as dependências de desenvolvimento e o navegador instalados, execute
`python scripts/gerar_manual_pdf.py` para reunir os capítulos em PDF.
O documento gerado fica fora do controle de versão. Faça as alterações
nos arquivos Markdown deste diretório.
