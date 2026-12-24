<img src="assets/presenca-clinica.svg" alt="" width="64">

# Presença Clínica

Aplicação web para registrar a frequência de pacientes em tratamentos com
várias sessões. A recepção cadastra o paciente, confirma cada comparecimento
e imprime uma ficha com entradas, saídas e procedimentos. A equipe de
auditoria pode consultar o histórico e os comprovantes.

**A demonstração usa biometria simulada.** O simulador compara uma amostra
de texto cadastrada com a que foi apresentada no atendimento. Use dados
fictícios. A integração com equipamento físico requer um conector próprio.

## Fluxo de atendimento

1. Cadastre o paciente e vincule os procedimentos. O catálogo inclui radioterapia.
2. Informe uma amostra de teste. Na tela de presença, repita a amostra para confirmar o atendimento.
3. Abra o histórico individual, filtre o período e consulte o comprovante.
4. Imprima a ficha de frequência. O nome da unidade vem do cadastro do paciente, quando disponível.

A administração gerencia as contas e os perfis de acesso. O sistema também
registra eventos de auditoria e exige nova autenticação para ações sensíveis.

## Executar localmente

Use Python 3.14 e PostgreSQL. Crie um banco vazio chamado `presenca_clinica`
e conceda ao usuário da aplicação permissão para criar as tabelas nesse banco.
No PowerShell, na raiz do projeto, instale as dependências e substitua
`usuario` e `senha` pelas credenciais locais.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PRESENCA_DATABASE_URL = "postgresql://usuario:senha@localhost:5432/presenca_clinica"
.\.venv\Scripts\python.exe main.py
```

Abra [a configuração inicial](http://127.0.0.1:8000/setup), crie o primeiro
administrador e entre em [login](http://127.0.0.1:8000/login). No primeiro
acesso, configure o segundo fator com um autenticador TOTP e guarde os códigos
de recuperação em local seguro.

O servidor lê as variáveis do processo. O [arquivo de exemplo](.env.example)
documenta as opções. O Docker Compose carrega o arquivo local `.env`.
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

A licença do projeto será definida antes da publicação. Os [componentes de
terceiros](docs/componentes-de-terceiros.md) mantêm suas próprias licenças.
