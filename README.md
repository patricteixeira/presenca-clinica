<img src="assets/presenca-clinica.svg" alt="" width="64">

# Presença Clínica

Aplicação web para registrar a frequência de pacientes em tratamentos com
várias sessões. A recepção cadastra o paciente, confirma cada comparecimento
e imprime uma ficha com entradas, saídas e procedimentos. A equipe de
auditoria pode consultar o histórico e os comprovantes.

**A demonstração usa biometria simulada.** O simulador compara uma amostra
de texto cadastrada com a que foi apresentada no atendimento. Use dados
fictícios. A integração com equipamento físico requer um conector próprio.

## Demonstração em vídeo

[![Do login à auditoria no Presença Clínica. Abrir a demonstração em formato horizontal.](docs/demonstracao/capa-horizontal.png)](docs/demonstracao/presenca-clinica.mp4?raw=true)

**[Assistir em tela horizontal · 2min53s](docs/demonstracao/presenca-clinica.mp4?raw=true)** ·
[Versão vertical · 3min06s](docs/demonstracao/presenca-clinica-vertical.mp4?raw=true) ·
[Capa vertical](docs/demonstracao/capa-vertical.png)

[Ver as 17 telas no computador e no celular](docs/demonstracao/telas/README.md)

As duas gravações usam dados fictícios, têm legendas em português e não têm áudio.
O formato horizontal é 16:9 e o vertical é 4:5. Os tempos abaixo indicam o início
de cada capítulo.

| Horizontal | Vertical | Etapa |
| --- | --- | --- |
| 00:00 | 00:00 | Login da recepção e verificação em duas etapas. |
| 00:15 | 00:16 | Cadastro de Caio, seleção do procedimento e primeira presença. |
| 00:45 | 00:47 | Lista de pacientes, busca por nome, filtro mensal e ficha para impressão. |
| 01:13 | 01:17 | Busca por prontuário e confirmação após uma amostra simulada recusada. |
| 01:30 | 01:35 | Histórico geral de presenças e liberação de um comprovante. |
| 01:52 | 02:01 | Criação de uma conta com o perfil de auditoria. |
| 02:17 | 02:27 | Conferência da integridade da trilha e do evento de criação da conta. |
| 02:35 | 02:47 | Consulta com permissão de leitura e encerramento da sessão. |

A interface gravada usa Merchant nos títulos e Synapsis nos textos e controles.
As fontes são locais e não acompanham o repositório. Em dispositivos sem
essas famílias, o navegador usa fontes alternativas.

## Antes de começar

Execute a demonstração em `127.0.0.1`. Em produção a entrada manual fica
bloqueada. O leitor ainda exige um canal autenticado. Para gravar a tela,
configure o segundo fator antes da gravação. Não mostre códigos de recuperação,
o segredo do autenticador nem o QR.

## Fluxo de atendimento

1. No **Painel**, busque pelo nome, documento ou prontuário. Em um primeiro atendimento, escolha **Cadastrar paciente**.
2. Para um novo cadastro, informe nome, documento e uma amostra fictícia de pelo menos quatro caracteres. Use **Salvar e ir para presença**. Para quem já tem cadastro, escolha **Registrar presença** no resultado da busca.
3. Confira o paciente pelos identificadores mascarados, repita a amostra e clique em **Confirmar presença**.
4. Use **Próximo atendimento** para começar outra busca. Para consultar o comprovante, confirme sua identidade. O histórico e a ficha de frequência permanecem disponíveis em **Pacientes**.

O [manual do operador](docs/manual-do-operador.md) detalha o atendimento.
O [contrato do fluxo](docs/fluxo-recepcao.md) explica o que o servidor verifica.

## Executar localmente

As instruções abaixo são para uma base descartável. Para usar uma conta web
sem permissão de criar tabelas, siga o [guia de implantação](DEPLOY.md).

Use Python 3.14 e PostgreSQL. Crie um banco vazio chamado `presenca_clinica`
e conceda ao usuário da aplicação permissão para criar as tabelas nesse banco.
No PowerShell, na raiz do projeto, instale as dependências e substitua
`usuario` e `senha` pelas credenciais locais.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --only-binary=:all: -r requirements-hashes.lock
$env:PRESENCA_DATABASE_URL = "postgresql://usuario:senha@localhost:5432/presenca_clinica"
.\.venv\Scripts\python.exe main.py
```

Abra [a configuração inicial](http://127.0.0.1:8000/setup), crie o primeiro
administrador e entre em [login](http://127.0.0.1:8000/login). No primeiro
acesso, configure o segundo fator com um autenticador TOTP e guarde os códigos
de recuperação em local seguro.

O servidor lê as variáveis do processo. O [arquivo de exemplo](.env.example)
documenta as opções. O Compose lê só as variáveis que cada serviço declara.
Em desenvolvimento, o sistema cria uma chave em `data/app_secret.key` quando
`APP_SECRET_KEY` não foi informada. Mantenha a chave privada e separada dos backups.

## Testar

Use outro banco, exclusivo para testes, chamado `presenca_clinica_test`.
A suíte cria e remove schemas temporários.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:APP_TEST_DATABASE_URL = "postgresql://usuario:senha@localhost:5432/presenca_clinica_test"
.\.venv\Scripts\python.exe -m pytest -q tests
```

## Segurança e limites da demonstração

O fluxo local não exige a execução dos inventários corporativos, do
acompanhamento de achados ou das tarefas de cópia. Esses comandos são
independentes da recepção. A implantação conectada tem requisitos próprios.
Consulte o [aceite de segurança](docs/aceite-seguranca.md) e as revisões
do ASVS [L1 e L2](docs/revisao-controles-l1-l2.md), [L3](docs/aceite-l3.md)
e dos [oito itens adicionais](docs/revisao-controles-l3.md). A [matriz ASVS](docs/matriz-asvs-5.csv),
a [matriz CIS v8](docs/matriz-cis-v8.csv) e a [revisão das 48 salvaguardas](docs/revisao-cis-v8.md)
registram evidências e limitações.

## Documentação

| Para | Consulte |
| --- | --- |
| Operar o sistema | [Manual do operador](docs/manual-do-operador.md) |
| Instalar e configurar | [Windows](docs/implantacao-local.md) · [Linux e Docker](DEPLOY.md) |
| Entender a implementação | [Arquitetura](docs/arquitetura.md) · [Tecnologias](docs/tecnologias-e-versoes.md) · [Identidade e isolamento](docs/identidade.md) |
| Integrar um leitor | [Configuração](docs/configurar-leitor.md) · [Contrato do provedor](docs/integracao-biometrica.md) |
| Avaliar uma instalação | [Dados e privacidade](docs/dados-e-privacidade.md) · [Operação](docs/runbook-operacao.md) · [Backup e restauração](scripts/BACKUP-RESTORE.md) |
| Trabalhar no código | [Manual de manutenção](docs/manutencao/README.md) · [Qualidade e testes](docs/qualidade-e-testes.md) |

## Licença

A licença do projeto ainda não foi definida. Os [componentes de terceiros](docs/componentes-de-terceiros.md)
mantêm suas próprias licenças.
