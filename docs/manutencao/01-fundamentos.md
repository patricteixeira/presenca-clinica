# 01 — Fundamentos do stack

**Camada 1.** Este capítulo é para quem programa, conhece banco relacional, mas nunca
trabalhou com Python web. Se você já usa Flask no dia a dia, **pule para o
[capítulo 02](02-stack-e-porques.md)** — não vai encontrar nada novo aqui.

O objetivo não é ensinar Python. É explicar as quatro ou cinco peças que você precisa
reconhecer para não travar ao abrir um arquivo deste projeto.

---

## 1. O caminho de uma requisição, em uma frase

O navegador manda HTTP para o **Waitress**, que traduz para um dicionário Python e
entrega ao **Flask**, que decide qual função chamar, essa função conversa com o
**PostgreSQL** através do **psycopg** e devolve HTML montado pelo **Jinja**.

Cada palavra em negrito é uma peça. Vamos uma a uma.

---

## 2. WSGI — o contrato entre servidor e aplicação

### O problema que ele resolve

Em Python não existe "o servidor web oficial". Existem vários (Waitress, Gunicorn,
uWSGI) e vários frameworks (Flask, Django, Pyramid). Sem um contrato comum, cada
combinação exigiria um adaptador próprio.

**WSGI** (*Web Server Gateway Interface*, PEP 3333) é esse contrato. Ele diz:

> Uma aplicação web é qualquer coisa que se possa **chamar** com dois argumentos —
> `environ` e `start_response` — e que devolva um iterável de bytes.

`environ` é um dicionário com a requisição inteira: método, caminho, cabeçalhos,
corpo. `start_response` é uma função que você chama para definir o status e os
cabeçalhos da resposta.

### Como aparece neste projeto

Em `app/web.py`, a classe `PresencaClinicaWebApp` implementa `__call__`:

```python
def __call__(self, environ, start_response):
    return self._flask_app.wsgi_app(environ, start_response)
```

É só isso. A classe é um **adaptador fino**: recebe a chamada WSGI e repassa para o
Flask interno. Ela existe por compatibilidade histórica (ver
[capítulo 09](09-historico-de-decisoes.md)), não porque acrescente comportamento.

**O que você precisa saber na prática:** quando ler `environ` no código (por exemplo
em `app/web_security.py`), está lendo dados crus da requisição, antes de o Flask
embrulhar tudo em objetos amigáveis.

---

## 3. Waitress — o servidor HTTP

Waitress é um servidor WSGI escrito em Python puro. Ele abre a porta TCP, fala HTTP e
chama a sua aplicação.

Neste projeto ele é iniciado em `app/web.py::run_server`. Você não interage com ele no
dia a dia — só precisa saber que é ele quem está atendendo em
`http://127.0.0.1:8000` quando você roda `python main.py`.

> **Importante:** Waitress serve HTTP puro. O HTTPS de produção é responsabilidade de
> um proxy reverso na frente (Nginx, Caddy, IIS) — ver [`DEPLOY.md`](../../DEPLOY.md).

---

## 4. Flask — o framework web

Flask faz três coisas que interessam aqui: **roteamento**, **ciclo de requisição** e
**contexto**.

### 4.1 Roteamento

Roteamento é a associação entre um caminho de URL e uma função Python. Em Flask isso
é um decorador:

```python
@operations_bp.route("/patients", methods=["GET"])
def patients_list():
    ...
```

Quando chega `GET /patients`, o Flask chama `patients_list()`. A função devolve HTML
(ou um objeto `Response`), e o Flask cuida do resto.

### 4.2 Blueprint — agrupamento de rotas

Um projeto com dezenas de rotas num arquivo só vira uma bagunça. **Blueprint** é o
mecanismo do Flask para agrupar rotas relacionadas em módulos separados e registrá-las
todas de uma vez.

Neste projeto há cinco, em `app/blueprints/`:

| Blueprint | Cuida de |
|---|---|
| `public.py` | Assets estáticos (CSS, logo, scripts), `/health`, `/readyz` |
| `auth.py` | `/login`, `/setup`, `/reauth`, `/logout` |
| `mfa.py` | `/mfa` e `/mfa/setup` — o segundo fator |
| `operations.py` | O sistema em si: pacientes, presença, registros, API |
| `admin.py` | `/users`, `/audit` |

Eles são registrados em `app/factory.py::create_flask_app`. Adicionar uma rota nova
significa escolher o blueprint certo e escrever a função lá — nada mais.

### 4.3 `before_request` e `after_request` — os ganchos

Flask permite registrar funções que rodam **antes de toda requisição** e **depois de
toda resposta**. É onde este sistema concentra a segurança transversal.

Em `app/factory.py`, o `before_request` faz, nesta ordem:

1. Gera um `request_id` para correlacionar logs
2. Valida o cabeçalho `Host` contra a allowlist
3. Redireciona para HTTPS se configurado
4. Aplica o limite de requisições (*rate limit*)
5. Carrega a sessão autenticada a partir do cookie
6. Decide se precisa redirecionar para `/setup`, `/login` ou `/mfa`

Se qualquer um desses passos devolver uma resposta, **a rota nem é chamada**. Esse é o
mecanismo central de proteção do sistema: uma rota nova nasce protegida por padrão,
porque o `before_request` roda antes dela sem que ninguém precise lembrar.

O `after_request` aplica os cabeçalhos de segurança e emite o log de acesso.

### 4.4 `g` — o carrinho da requisição

`g` é um objeto global do Flask que dura **apenas uma requisição**. Serve para o
`before_request` deixar algo pronto para a rota usar.

Neste projeto, o mais importante é `g.auth_session`: o `before_request` resolve o
cookie de sessão e deixa ali o usuário autenticado. Toda rota simplesmente lê
`g.auth_session` — nenhuma delas reimplementa a leitura de cookie.

### 4.5 `context_processor` — variáveis em todo template

Um `context_processor` injeta variáveis em **todos** os templates automaticamente. Em
`app/factory.py` ele fornece o "contexto do shell": quem está logado, o rótulo do
papel, e um conjunto de flags de permissão (`can_users_manage`, `can_audit_view`, …).

É por isso que `layout.html` consegue esconder itens de menu sem que cada rota precise
passar essas flags manualmente.

> **Pegadinha:** valores passados explicitamente em `render_template(...)` **vencem** os
> do context processor. Isso é usado de propósito em `error.html`, que passa
> `auth_session=None` para forçar o shell deslogado. Ver
> [capítulo 08](08-depuracao-e-armadilhas.md).

---

## 5. Jinja — o motor de templates

Jinja monta HTML a partir de arquivos `.html` com marcações. Três construções cobrem
99% do que você verá em `app/templates/`:

```jinja
{{ variavel }}                     {# imprime um valor #}
{% if condicao %} ... {% endif %}  {# lógica #}
{% for item in lista %} ... {% endfor %}
```

Além disso, dois mecanismos de reuso:

- **Herança** — `layout.html` define a casca (topo, menu, rodapé) e as páginas fazem
  `{% extends "layout.html" %}`, preenchendo blocos.
- **Macros** — `_macros.html` guarda fragmentos reutilizáveis (`page_header`, `metric`,
  `text_input`, `pagination`). São como funções que devolvem HTML.

### O autoescape — e por que ele importa

Jinja **escapa automaticamente** o conteúdo de `{{ }}`. Se uma variável contiver
`<script>`, o navegador vai exibir o texto, não executar. É a defesa nativa contra XSS,
e é o motivo de nenhuma rota precisar sanitizar HTML manualmente.

Uma URL com parâmetros usa `&` quando interpretada pelo navegador e `&amp;` na
representação HTML de um atributo `href`. Isso é correto e não perde parâmetros.
Use o autoescape normal para URLs montadas com `urlencode`. `|safe` marca conteúdo
como HTML confiável e desativa o escape; não é uma exigência geral de links.
Alguns testes legados comparam a representação literal do HTML: isso é um contrato
textual específico, distinto do comportamento da URL no navegador.


---

## 6. PostgreSQL e psycopg — o acesso a dados

### psycopg 3

`psycopg` é o driver PostgreSQL para Python. Neste projeto é usado **direto**, com SQL
escrito à mão — não há ORM. O motivo está no [capítulo 02](02-stack-e-porques.md).

O que você precisa reconhecer:

```python
connection.execute(
    "SELECT * FROM patients WHERE id = %s",
    (patient_id,),
)
```

O `%s` **não é formatação de string do Python**. É o marcador de parâmetro do psycopg:
o driver envia o SQL e os valores separadamente, e o banco nunca interpreta o valor
como comando. É isso que impede SQL injection.

> **Regra inegociável:** nunca monte SQL com f-string ou concatenação usando dado que
> venha do usuário. Sempre `%s` com a tupla de parâmetros.

### `row_factory=dict_row`

O pool é configurado com `dict_row` (`app/database.py::_pool_for`), então cada linha
volta como dicionário: você escreve `row["full_name"]`, não `row[3]`. Isso torna o
código legível e imune a mudança de ordem de colunas.

### Pool de conexões

Abrir conexão com PostgreSQL é caro (handshake TCP, autenticação, alocação no
servidor). Um **pool** mantém conexões abertas e as empresta.

Neste projeto o pool vive em `app/database.py`, com tamanho máximo configurável por
`APP_DB_POOL_MAX_SIZE` (padrão 10). Você o usa sempre pelo mesmo contexto:

```python
with get_connection() as connection:
    connection.execute(...)
```

Ao sair do `with`, a transação é confirmada e a conexão volta ao pool. **Você nunca
chama `commit()` manualmente** — `get_connection` já abre uma transação e a fecha por
você. (De fato, `ConnectionProxy.commit()` é um no-op justamente para que código
legado que chamava `commit()` não quebre nem confunda.)

---

## 7. Type hints e as ferramentas de qualidade

O projeto usa **anotações de tipo obrigatórias**:

```python
def buscar(self, patient_id: int) -> Patient | None:
    ...
```

Isso não muda o comportamento em execução — Python ignora as anotações. Quem as usa é
o **pyright**, que lê o código e aponta erros de tipo antes de rodar. Junto dele:

- **flake8** — estilo e complexidade (limite: complexidade ciclomática 10, linha 127)
- **compileall** — garante que todo arquivo compila

Os três, mais os testes, formam o *validation gate*. Ver
[capítulo 07](07-testes-e-gate.md).

Todo módulo começa com `from __future__ import annotations`. Isso faz as anotações
serem tratadas como texto, o que evita problemas de referência circular e permite usar
sintaxe moderna (`int | None`) sem preocupação de versão.

---

## 8. Glossário rápido

| Termo | Significado neste projeto |
|---|---|
| **WSGI** | Contrato entre servidor HTTP e aplicação Python |
| **Blueprint** | Módulo Flask que agrupa rotas relacionadas |
| **`g`** | Objeto de escopo de requisição; carrega `auth_session`, `request_id` |
| **Context processor** | Injeta variáveis em todos os templates |
| **Macro** | Fragmento reutilizável de template Jinja |
| **Autoescape** | Escape automático de HTML pelo Jinja (defesa contra XSS) |
| **Pool** | Conjunto de conexões PostgreSQL reaproveitadas |
| **`dict_row`** | Faz cada linha do banco voltar como dicionário |
| **Repositório** | Classe que concentra o SQL de uma entidade |
| **Serviço** | Classe com a regra de negócio, acima do repositório |
| **Índice cego** | Hash que permite buscar sem guardar o valor em claro |
| **Estágio `mfa_pending`** | Sessão com senha validada mas segundo fator pendente |

---

**Próximo:** [02 — O stack e os porquês](02-stack-e-porques.md), que explica por que
cada uma dessas peças foi escolhida em vez das alternativas.
