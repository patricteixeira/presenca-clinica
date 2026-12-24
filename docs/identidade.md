# Identidade e isolamento do Presença Clínica

O domínio central é o registro de frequência de pacientes. Conferir a amostra,
registrar entrada e saída e consolidar os atendimentos independem da identidade
visual e da organização que opera a instalação.

## Contrato de apresentação

| Entrada | Tipo e restrições | Saída |
| --- | --- | --- |
| `APP_TITLE`, `APP_TAGLINE` | Constantes `str` em UTF-8 | “Presença Clínica” e “Frequência de pacientes” no cabeçalho e na ficha. O título identifica também a CLI, o emissor TOTP, o log de início e a segunda linha dos comprovantes. |
| `GET /assets/presenca-clinica.svg` | Sem parâmetros ou autenticação | Símbolo local em `image/svg+xml`, sem referências externas. |
| `GET /patients/<int:patient_id>/frequency-sheet` | Paciente existente, permissões de leitura de pacientes e registros, acesso à unidade | HTML com frequência individual. A unidade de cadastro é opcional e vem exclusivamente de `patient.unit_id: int ou None`. |

Após verificar as permissões, a camada web resolve a unidade pelo identificador
do cadastro. O nome é texto escapado pelo Jinja. Se a unidade não existir ou
não tiver sido atribuída, o espaço permanece em branco. A unidade indica o
cadastro atual do paciente e não comprova onde ocorreu cada atendimento.
Não há prestador, número de registro, endereço ou razão social predefinidos.
`FrequencySheetService.build_for_patient(patient_id: int) -> FrequencySheetData`
retorna apenas os dados do paciente e dos atendimentos. Mantêm-se as respostas
403 para acesso negado e 404 para paciente inexistente.

## Instalação independente

| Entrada | Tipo e restrições | Efeito |
| --- | --- | --- |
| `PRESENCA_DATABASE_URL` | Texto com DSN PostgreSQL explícito | Banco da instalação. A ausência gera `RuntimeError` antes de conectar. A aplicação e os utilitários não herdam a conexão genérica de outros projetos. |
| `APP_TEST_DATABASE_URL` | Texto com DSN de teste, banco separado | Schemas de teste com prefixo `pc_` e 24 dígitos hexadecimais. |
| `APP_DATA_PROTECTION_CONTEXT` | Texto, padrão `presenca-clinica.data.v1` | Contexto estável, independente do texto exibido. |
| `APP_DATA_PROTECTION_LEGACY_CONTEXTS` | CSV de textos, padrão vazio | Nenhum contexto extra é tentado sem configuração explícita. |

Use um banco novo e chaves próprias. Alterar o contexto ou a chave de uma
instalação em uso pode impedir a leitura dos dados. Os cookies da aplicação
usam os nomes `presenca_clinica_session` e `presenca_clinica_login_csrf`.

## Conteúdo distribuível

O código, os testes, as instruções, os recursos locais e os avisos das
dependências são versionados. Dados de execução, credenciais, cópias de
segurança, documentos privados e configurações pessoais ficam de fora.
Use dados sintéticos em demonstrações.
