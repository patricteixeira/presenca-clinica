# Integração com leitor biométrico real — contrato `BiometricProvider`

> **Limite desta versão**. A simulação só funciona em ambiente local com
> dados fictícios. Produção exige preparação separada da base e recusa o
> texto do simulador. Configurar uma classe de leitor ainda exige integrar
> e homologar o canal autenticado de captura. Consulte o
> [aceite atual](aceite-seguranca.md) e o [guia de implantação](../DEPLOY.md).

**Público-alvo:** fornecedor do leitor biométrico (fabricante ou integrador) que implementará
o conector entre o hardware real e o sistema Presença Clínica.

**Objetivo deste documento:** permitir que a integração seja implementada **sem ler o
código-fonte do sistema**. Tudo o que o conector precisa cumprir está especificado aqui —
assinaturas, tipos, semântica de cada campo, restrições de runtime, instalação e critérios
de aceitação.

---

Para instalar o conector, comece pelo [roteiro de configuração do leitor](configurar-leitor.md).
Este documento detalha a interface que o fornecedor deve implementar. Nenhum
equipamento foi homologado pelo autor; o simulador não é um leitor real.

## 1. Visão geral

O Presença Clínica é um sistema web para cadastro de
pacientes, registro de presença por biometria e auditoria. O sistema **não** implementa
algoritmos biométricos: ele delega essa responsabilidade a um objeto chamado *provider*,
que o integrador implementa e a equipe ativa por configuração — sem alterar uma linha
do código do sistema.

O sistema chama o provider em exatamente **dois momentos**:

| Momento | Método chamado | Contexto |
|---|---|---|
| **Matrícula** (cadastro ou recadastro do paciente) | `enroll(sample)` | A recepção cadastra um paciente e captura a amostra biométrica. O provider transforma a amostra em um *template* (modelo biométrico), que o sistema persiste. |
| **Verificação** (registro de presença) | `verify(sample, template)` | O paciente comparece; uma nova amostra é capturada e comparada com o template salvo na matrícula. O provider decide se houve correspondência. |

**Todo o restante é responsabilidade do sistema**, não do provider:

- **Persistência do template** — o template é serializado em JSON e gravado no banco
  PostgreSQL **cifrado em repouso** (o fornecedor não precisa cifrar nada);
- **Anonimização** — quando um paciente é removido, o template é apagado pelo sistema;
- **Auditoria** — cada cadastro e cada presença geram eventos numa trilha de auditoria
  com encadeamento de hash;
- **Interface web, sessões, controle de acesso, comprovantes** — tudo do sistema.

O provider é, portanto, um componente pequeno: uma classe Python com um atributo e dois
métodos.

> **Nota sobre a captura:** no lado do servidor, a amostra chega como um campo de texto
> do formulário web (ver seção 4). Como a leitura do dedo no balcão chega até esse campo
> (agente local, extensão, SDK JavaScript do fabricante etc.) é uma decisão do fornecedor
> em conjunto com a equipe responsável e está **fora** do escopo deste contrato.

---

## 2. O contrato exato

O contrato é definido como um `Protocol` do Python (tipagem estrutural): a classe do
fornecedor **não precisa herdar de nada** — basta expor o atributo e os dois métodos com
estas assinaturas exatas.

```python
class BiometricProvider(Protocol):
    """Define o contrato de integração para biometria."""

    provider_name: str

    def enroll(self, sample: str) -> BiometricTemplate:
        """Matrícula: transforma a amostra capturada em um template persistível."""
        ...

    def verify(self, sample: str, template: BiometricTemplate) -> BiometricVerification:
        """Verificação: compara uma nova amostra com o template salvo."""
        ...
```

- `provider_name` é um identificador curto e estável do conector (ex.: `"leitor-exemplo"`).
  Ele aparece nos registros de presença e nos comprovantes impressos, então escolha um
  nome legível.
- Os dois métodos recebem e devolvem os *dataclasses* descritos a seguir. Eles são
  importáveis de `app.services.biometric`:

```python
from app.services.biometric import BiometricTemplate, BiometricVerification
```

### 2.1 `BiometricTemplate` — o que `enroll` devolve

```python
@dataclass(slots=True)
class BiometricTemplate:
    provider: str
    algorithm: str
    iterations: int
    salt: str
    digest: str
    enrolled_at: str

    def to_json(self) -> str: ...            # json.dumps(asdict(self))

    @classmethod
    def from_json(cls, payload: str) -> "BiometricTemplate": ...
```

| Campo | Tipo | Semântica | Quem define o conteúdo |
|---|---|---|---|
| `provider` | `str` | Identificador do provider que gerou o template. Preencha com o seu `provider_name`. Use este campo em `verify` para recusar templates de outro provider (ver seção 4.4). | Fornecedor |
| `algorithm` | `str` | Nome do algoritmo/formato do template, conforme o SDK do leitor (ex.: `"ansi-378"`, `"proprietario-v2"`). O sistema não interpreta este valor. | Fornecedor |
| `iterations` | `int` | Parâmetro numérico livre do algoritmo. Se o SDK não tiver nada equivalente, use `0`. **Precisa ser um inteiro** (é serializado como número JSON). | Fornecedor |
| `salt` | `str` | Campo textual livre (material auxiliar do algoritmo). Se não houver equivalente, use `""`. Conteúdo binário deve ser transportado em base64. | Fornecedor |
| `digest` | `str` | O corpo do template propriamente dito — o modelo biométrico que o SDK produz na matrícula. Conteúdo binário deve ser transportado em **base64**. | Fornecedor |
| `enrolled_at` | `str` | Data/hora da matrícula. O sistema trata como texto informativo; recomenda-se ISO 8601 em UTC no formato `"AAAA-MM-DDTHH:MM:SSZ"` (é o formato usado internamente pelo sistema). | Fornecedor |

**Regra inegociável:** o template inteiro precisa sobreviver a uma ida e volta por
`to_json()` / `from_json()`. Na prática:

- `to_json()` faz `json.dumps` dos seis campos — logo todos os valores precisam ser
  serializáveis em JSON (strings e inteiro). **Bytes crus não são aceitos**: codifique
  em base64 antes de guardar em `salt`/`digest`.
- `from_json()` reconstrói o dataclass com exatamente essas seis chaves. Não é possível
  adicionar campos extras; se o SDK precisar de mais dados, agregue-os dentro de `digest`
  (por exemplo, um JSON próprio do fornecedor codificado em base64).
- O sistema chama `to_json()` logo após `enroll` e persiste a string resultante **cifrada**
  no banco. Na verificação, chama `from_json()` sobre o valor decifrado e entrega o
  dataclass reconstituído ao seu `verify`.

> **Recomendação de privacidade (LGPD):** grave no template apenas o modelo derivado que
> o SDK produz — **nunca** a imagem crua da digital. A criptografia em repouso é do
> sistema, mas a minimização do dado é responsabilidade do conector.

### 2.2 `BiometricVerification` — o que `verify` devolve

```python
@dataclass(slots=True)
class BiometricVerification:
    matched: bool
    score: float
    provider: str
    device_available: bool = True
```

| Campo | Tipo | Semântica |
|---|---|---|
| `matched` | `bool` | Decisão final: `True` = presença confirmada; `False` = recusada. **O sistema usa apenas este campo para decidir** — não aplica limiar sobre `score`. Qualquer política de limiar de similaridade deve estar embutida no provider. |
| `score` | `float` | Pontuação de similaridade, em escala definida pelo fornecedor. É gravada no registro de presença e impressa no comprovante, para fins de auditoria. Se o SDK só devolve decisão binária, use `1.0`/`0.0`. |
| `provider` | `str` | Identificador do provider que tomou a decisão (normalmente o seu `provider_name`). É gravado no registro de presença como o “modo biométrico” e aparece no comprovante. |
| `device_available` | `bool` | **Opcional, padrão `True`.** Marque `False` quando a recusa se deve a **falha do leitor** (sensor desconectado, SDK sem resposta, driver caído) e não à digital do paciente. Ver a seção 2.3. |

### 2.3 `device_available` — separando leitor quebrado de dedo errado

A seção 4.4 proíbe `verify` de levantar exceção. A consequência indesejada é que, sem
nenhum sinal adicional, **um leitor morto chega à recepção com a mesma mensagem de um
dedo errado** — `"Falha na validação biométrica. Tente novamente."` O operador insiste,
com o paciente na fila, e ninguém descobre que o hardware caiu.

Marcando `device_available=False`, o sistema levanta um erro dedicado
(`BiometricDeviceUnavailableError`) e exibe outra orientação:

> Leitor biométrico indisponível. Acione o suporte técnico — não é problema da digital
> do paciente.

```python
def verify(self, sample, template):
    if not self._dispositivo_conectado():
        return BiometricVerification(
            matched=False, score=0.0,
            provider=self.provider_name,
            device_available=False,          # <- falha de hardware, não de digital
        )
    ...
```

O campo tem padrão `True`, então um conector que o ignore continua funcionando
exatamente como antes. Mas implementá-lo é a diferença entre a equipe técnica ser
avisada e a recepção ficar tentando de novo.

### 2.4 `self_test()` — método opcional para a sonda de prontidão

Se o conector expuser `self_test() -> bool`, o sistema o usa para reportar o estado do
leitor em `GET /readyz`, no campo `checks.biometric_reader`:

```json
{"status": "ready", "checks": {"database": true, "biometric_reader": "ok"}}
```

Valores: `"ok"`, `"indisponivel"`, `"nao-suportado"` (o conector não implementa o
método — não é falha).

Requisitos: **não consumir uma captura** (é chamado por sondagem periódica) e ser
rápido. Se levantar exceção, o sistema trata como `"indisponivel"` e segue — a sonda
nunca derruba a aplicação por causa do leitor.

> **O estado do leitor não muda o código HTTP de `/readyz`.** Com o sensor fora, o
> sistema continua fazendo cadastro, consulta, folha de frequência e auditoria; tirar a
> aplicação inteira de rotação porque um dispositivo USB caiu seria pior que o problema.
> O campo existe para o monitoramento alertar sem interromper o atendimento.

---

## 3. Como e quando o sistema chama o provider

### 3.1 Matrícula (`enroll`)

- No **cadastro** de um paciente novo, a amostra biométrica é **obrigatória** — o
  formulário é recusado antes de chegar ao provider se vier vazia.
- Na **edição** de um paciente, `enroll` só é chamado quando uma **nova** amostra é
  informada; sem nova amostra, o template existente é preservado intacto.
- O retorno de `enroll` é imediatamente serializado (`to_json()`) e persistido cifrado
  junto ao cadastro do paciente.

### 3.2 Verificação (`verify`)

- No registro de presença, o sistema:
  1. valida a amostra recebida (não vazia, dentro do limite de tamanho — seção 4.3);
  2. carrega o paciente e reconstrói o template com `BiometricTemplate.from_json(...)`;
  3. chama `verify(amostra, template)`;
  4. se `matched=True`, grava o registro de presença com status `CONFIRMADO`,
     armazenando `score` e `provider` do resultado, e gera o comprovante;
  5. se `matched=False`, **nenhum registro é criado** — a operação é abortada e a
     recepção vê a mensagem “Falha na validação biométrica. Tente novamente.” com
     status HTTP 400. O paciente pode tentar de novo em seguida.

- Pacientes sem biometria cadastrada nem chegam ao provider: o sistema recusa a operação
  antes, com mensagem própria.

---

## 4. Restrições de runtime (obrigatórias)

### 4.1 Construtor sem argumentos

O sistema instancia a classe do fornecedor com `Classe()` — **sem nenhum argumento**.
Toda configuração do leitor (porta, endereço do serviço do SDK, limiar de similaridade,
timeout etc.) deve vir de **variáveis de ambiente próprias do fornecedor**, lidas no
`__init__` ou sob demanda. Sugestão: use um prefixo próprio (ex.: `LEITOR_XYZ_PORTA`)
para não colidir com as variáveis `APP_*` do sistema.

### 4.2 Concorrência — implementação thread-safe

O servidor de aplicação (Waitress) atende requisições com **8 threads de trabalho**.
O provider é instanciado **no boot** e cada instância é **compartilhada por todas as
threads** — `enroll` e `verify` podem ser chamados concorrentemente.

Além disso, a classe é instanciada **mais de uma vez no mesmo processo** (o serviço de
pacientes e o serviço de presença constroem cada um a sua instância). Consequências
práticas:

- Não guarde estado mutável de requisição em atributos da instância sem proteção
  (use `threading.Lock` quando necessário);
- Não presuma singleton: se o acesso ao dispositivo/SDK for exclusivo, serialize-o com
  um lock **em nível de módulo**, não da instância;
- O `__init__` roda durante o boot da aplicação — falhas ali impedem o sistema de subir
  (o que pode ser desejável para configuração inválida, mas evite depender de o leitor
  estar fisicamente conectado no momento do boot, ou o sistema não subirá sem ele).

### 4.3 Formato e limite da amostra (`sample`)

- A amostra chega como **string** (`str`), vinda de um campo de formulário web. O sistema
  remove espaços em branco das pontas antes de chamar o provider.
- Limite máximo: **256 caracteres** (constante `MAX_BIOMETRIC_SAMPLE_LENGTH`). Amostras
  maiores são recusadas pelo sistema **antes** de chegar ao provider, com mensagem de
  erro ao operador.
- Se o leitor produz payload **binário**, transporte-o como **base64** — atenção: 256
  caracteres de base64 comportam no máximo **192 bytes**. Se o dado de captura do seu
  SDK for maior que isso, a amostra enviada ao servidor deve ser uma referência compacta
  (por exemplo, um identificador de captura resolvido pelo agente local do fornecedor),
  e não o payload inteiro.
- Nos fluxos normais a amostra nunca chega vazia (o sistema valida antes), mas trate
  entradas inesperadas de forma defensiva mesmo assim.

### 4.4 Tratamento de erros — regra assimétrica

| Método | Entrada inválida / falha de leitura | Comportamento exigido |
|---|---|---|
| `enroll` | Amostra malformada, captura de baixa qualidade, leitor indisponível | **Levante `ValueError` com mensagem legível em português.** A mensagem é exibida tal qual ao operador na tela de cadastro (com HTTP 400), e o cadastro não é salvo. Ex.: `raise ValueError("Não foi possível ler a digital. Limpe o sensor e capture novamente.")` |
| `verify` | Amostra malformada, template corrompido, template de outro provider | **Nunca levante exceção por entrada malformada — retorne `matched=False`** (com `score=0.0`). A recepção verá a mensagem padrão de falha de validação e poderá tentar de novo. |

Motivação da regra do `verify`: o template vem do banco e pode, em cenários reais, ter
sido gerado por **outro provider** — tipicamente o provedor simulado usado na fase de
demonstração (`provider="mock-token"`), quando pacientes foram cadastrados antes da
chegada do leitor real. O conector deve inspecionar `template.provider` (e/ou
`template.algorithm`) e devolver `matched=False` para templates que não reconhece, em vez
de quebrar. Esses pacientes precisarão de recadastro biométrico — fluxo que a edição de
paciente já cobre (seção 3.1).

---

## 5. Instalação e ativação

### 5.1 Empacotamento

Entregue o conector como um **módulo (ou pacote) Python importável** no `PYTHONPATH` do
processo da aplicação — por exemplo, um pacote `integracao` instalado via
`pip install` no mesmo ambiente virtual do sistema, ou um diretório adicionado ao
`PYTHONPATH`. Dependências do SDK (DLLs, serviços do fabricante) acompanham o pacote,
conforme a documentação do próprio fornecedor.

### 5.2 Ativação por configuração

Em produção, instale o adaptador como um arquivo `.py` de nível superior
em caminho de importação protegido. Defina `APP_BIOMETRIC_PROVIDER_SHA256`
com os 64 dígitos hexadecimais da versão homologada, obtidos por canal de
confiança. O módulo é conferido antes da importação. A forma com ponto,
como `integracao.leitor`, fica restrita ao desenvolvimento. Controle à parte
o SDK, os drivers e as bibliotecas nativas. O verificador só deve ser usado
com código previamente revisado em ambiente isolado.

Indique o adaptador por `modulo:Classe` no ambiente do serviço.

```bash
APP_BIOMETRIC_PROVIDER=leitor_autorizado:LeitorExemplo
```

- Vazia no desenvolvimento, a aplicação usa o provedor **simulado** de demonstração
  (`MockBiometricProvider`), que apenas compara um token de texto — não faz biometria real.
- Preenchida, o sistema importa o módulo, localiza a classe e a instancia **no boot**.

### 5.3 Validação no boot — falhas com mensagem clara

O sistema valida o contrato **antes de subir**. Se algo estiver errado, a aplicação se
recusa a iniciar com um erro explícito (`RuntimeError`), em vez de falhar no meio de um
cadastro:

| Problema | Mensagem (resumo) |
|---|---|
| Spec sem `:` ou incompleto | `APP_BIOMETRIC_PROVIDER='...' inválido: use o formato 'modulo:Classe' (...)` |
| Módulo não importável | `APP_BIOMETRIC_PROVIDER aponta para módulo não importável '...'` |
| Classe inexistente no módulo | `APP_BIOMETRIC_PROVIDER: a classe '...' não existe em '...'` |
| Contrato incompleto | `APP_BIOMETRIC_PROVIDER: '...' não cumpre o contrato BiometricProvider — faltam: ...` (lista o que falta entre `provider_name`, `enroll`, `verify`) |
| Construtor exige argumentos | `... tem construtor com argumentos obrigatórios (...) — o sistema instancia o conector sem argumentos.` |
| Assinatura de `enroll`/`verify` incompatível | `... tem 'enroll' com assinatura incompatível (missing a required argument: 'limiar'). A forma esperada é: enroll(self, sample: str) -> BiometricTemplate` |
| `provider_name` vazio | `... precisa de um 'provider_name' não vazio — ele identifica os templates gravados e aparece no comprovante.` |

A checagem de **assinatura** importa mais do que parece. Um conector com
`enroll(self, sample, limiar)` tem o atributo `enroll` e passaria numa verificação
superficial: a aplicação subiria normalmente e só quebraria no cadastro do primeiro
paciente, com um `TypeError` sem contexto na tela da recepção.

### 5.4 Guarda de produção contra o provedor simulado

O servidor web em `APP_ENV=production` exige `APP_BIOMETRIC_PROVIDER`
configurado e `APP_ALLOW_MOCK_BIOMETRICS=false`. Essa checagem de configuração
não comprova a origem da captura. O conector ainda requer homologação.

O cadastro recusa modelo de outro provedor ou sem digest. A conferência
exige o mesmo provedor no modelo e no resultado, disponibilidade explícita,
correspondência positiva e pontuação finita. Uma falha ou resposta incoerente
interrompe a operação sem gravar presença. O código público não inclui um
canal autenticado até um sensor físico. Veja os [critérios de liberação](avaliacao-seguranca.md).

---

## 6. Implementação do conector específico do fabricante

O SDK depende do modelo escolhido; o projeto não entrega implementação universal
de driver. O fornecedor deve mapear suas operações para o contrato das seções 2–4:

| Operação do conector | Implementação exigida no SDK/serviço |
| --- | --- |
| Construtor sem argumentos | Ler a configuração do fabricante; inicializar cliente/serviço sem capturar digital. |
| `enroll(sample)` | Resolver a captura, validar qualidade e produzir o template real do SDK. Retornar `BiometricTemplate`. |
| `verify(sample, template)` | Conferir provider/formato; comparar nova captura com o template pelo algoritmo do fabricante. Retornar `BiometricVerification`. |
| Leitor indisponível | Em matrícula, `BiometricDeviceUnavailableError`; em verificação, `matched=False` e `device_available=False`. |
| `self_test()` opcional | Consultar disponibilidade real, sem consumir captura. |

Não substituir o algoritmo do fabricante por igualdade de strings/bytes nem retornar
disponibilidade fixa. Isso produziria outro simulador com nome de leitor. Os conectores
fictícios em `tests/` são somente instrumentos de teste do contrato.

O nome da classe e as variáveis do fornecedor acompanham o pacote de integração.
Após instalá-lo, configure `APP_BIOMETRIC_PROVIDER=modulo:Classe` e reinicie o processo.
O verificador é uma conferência parcial automatizada, não prova de precisão do leitor:

```bash
python scripts/verificar_provider.py leitor_autorizado:LeitorExemplo
```

Sem amostras, o ciclo completo fica pulado. Com amostras, o verificador reutiliza a
referência fornecida para matrícula e comparação; referências de uso único exigem
um recurso de teste do fornecedor ou teste equivalente. Capturas novas do mesmo dedo
e de outro dedo precisam ser verificadas no fluxo web com o equipamento real.

---

## 7. Checklist de aceitação do fornecedor

### 7.0 Verificador automático — comece por aqui

Antes de qualquer verificação manual, rode o verificador de conformidade. Ele
transforma este documento em um comando com resultado **aprovado/reprovado**, e **não
precisa de banco de dados, de paciente nem do autor do sistema**:

```bash
python scripts/verificar_provider.py leitor_autorizado:LeitorExemplo
```

Com o leitor conectado e duas capturas em mãos, ele também exercita o ciclo completo:

```bash
python scripts/verificar_provider.py leitor_autorizado:LeitorExemplo \
    --amostra "<captura do dedo cadastrado>" \
    --amostra-errada "<captura de outro dedo>"
```

O que ele confere:

| Verificação | O que reprova |
|---|---|
| Resolução e validação de boot | Spec inválido, construtor exigente, assinatura incompatível, `provider_name` vazio |
| `verify` recusa template de outro provider | Levantar exceção ou aceitar template `mock-token` |
| `verify` é robusto | Explodir com amostra vazia, lixo ou template corrompido |
| `enroll` falha corretamente | Levantar algo que não seja `ValueError`, ou `ValueError` sem mensagem |
| Concorrência | Travar ou corromper estado com 8 chamadas simultâneas |
| `self_test()` | Não reprova — avisa que a sonda de prontidão ficará cega |
| Limite da amostra | Captura acima de 256 caracteres |
| Ciclo completo | `enroll` não devolver `BiometricTemplate`, template não sobreviver ao JSON, recusar a própria amostra, ou aceitar a amostra errada |

Sai com código **0** quando aprovado e **1** quando há qualquer reprovação — pode ser
usado como *gate* automático na homologação do fornecedor.

> O verificador cobre o contrato de software. **Não substitui** a medição de FAR/FRR nem
> o fluxo ponta a ponta pela interface web (itens 3 e 4 abaixo), que exigem hardware e
> julgamento humano.

### 7.1 Verificações no ambiente do sistema

Com o pacote do conector instalado no mesmo ambiente Python do sistema (e o banco de
testes configurado em `APP_TEST_DATABASE_URL`, conforme o `README`):

1. **Mecanismo de injeção** — os testes do resolvedor de provider devem passar:

   ```bash
   python -m unittest tests.test_runtime -v
   ```

2. **Suíte completa** — rodar a suíte do sistema com o pacote do fornecedor instalado,
   para garantir que ele não introduz conflito de dependências nem quebra de importação:

   ```bash
   python -m unittest discover -s tests -v
   ```

   Observação: os testes automatizados do sistema injetam explicitamente o provedor
   simulado nos fluxos web — eles validam o **sistema hospedeiro**, não o leitor. A
   validação do leitor em si é feita nos itens 3 e 4.

3. **Smoke test de boot** — com o conector configurado, a aplicação deve subir sem erro:

   ```bash
   # PowerShell
   $env:APP_BIOMETRIC_PROVIDER = "leitor_autorizado:LeitorExemplo"
   python main.py
   ```

   E, com um spec propositalmente errado (ex.: sem `:`), deve **falhar no boot** com a
   mensagem clara da seção 5.3 — nunca subir e quebrar depois.

4. **Fluxo ponta a ponta com hardware real**, pela interface web:
   - cadastrar um paciente capturando a digital no leitor → cadastro salvo;
   - registrar presença com o **dedo correto** → registro `CONFIRMADO` e comprovante
     gerado, exibindo o `provider_name` e o `score` do conector;
   - registrar presença com o **dedo errado** → mensagem “Falha na validação biométrica.
     Tente novamente.”, **sem** registro criado;
   - **desconectar o leitor** e tentar registrar presença → mensagem “Leitor biométrico
     indisponível. Acione o suporte técnico…”, distinta da anterior (exige
     `device_available=False`, seção 2.3);
   - com o leitor desconectado, `GET /readyz` deve reportar
     `"biometric_reader": "indisponivel"` e **continuar respondendo 200** (seção 2.4);
   - reiniciar a aplicação e repetir a verificação → o template persistido continua
     válido (ida e volta por JSON + criptografia em repouso).

### 7.2 Testes próprios recomendados (responsabilidade do fornecedor)

- **Ida e volta do template:** `BiometricTemplate.from_json(t.to_json())` reconstrói um
  template equivalente e `verify` continua funcionando sobre ele.
- **Robustez do `verify`:** nunca levanta exceção para — amostra vazia ou com lixo,
  base64 inválido, template com `digest` corrompido, template com `provider`
  desconhecido (incluindo `"mock-token"`). Em todos os casos, `matched=False`.
- **Mensagens do `enroll`:** toda falha de captura levanta `ValueError` com mensagem em
  português compreensível por um operador de recepção.
- **Limite de amostra:** o lado de captura nunca envia mais de 256 caracteres.
- **Concorrência:** `enroll`/`verify` chamados simultaneamente de 8 threads (o paralelismo
  real do servidor) não corrompem estado nem travam o dispositivo.
- **Taxas biométricas:** FAR/FRR medidas com o limiar escolhido, documentadas para o
  responsável homologar a política de aceitação.
- **Indisponibilidade do leitor:** com o sensor desconectado, `enroll` falha com mensagem
  clara e `verify` recusa (`matched=False`) — a aplicação continua de pé.

---

## 8. Referência rápida

| Item | Valor |
|---|---|
| Contrato | `provider_name: str`; `enroll(sample: str) -> BiometricTemplate`; `verify(sample: str, template: BiometricTemplate) -> BiometricVerification` |
| Import dos tipos | `from app.services.biometric import BiometricTemplate, BiometricVerification` |
| Ativação | `APP_BIOMETRIC_PROVIDER=modulo:Classe` (pacote no `PYTHONPATH`) |
| Construtor | Sem argumentos; configuração via variáveis de ambiente do fornecedor |
| Concorrência | Instâncias compartilhadas por 8 threads; mais de uma instância por processo |
| Amostra | `str` de formulário web, máx. 256 caracteres (base64 ⇒ até 192 bytes) |
| Erro em `enroll` | `ValueError` com mensagem legível (exibida ao operador, HTTP 400) |
| Erro em `verify` | Proibido levantar por entrada malformada — retornar `matched=False` |
| Persistência | Template como JSON, cifrado em repouso pelo sistema; apagado na anonimização |
| Produção | Servidor web recusa simulador e exige conector configurado e homologado pela equipe |
