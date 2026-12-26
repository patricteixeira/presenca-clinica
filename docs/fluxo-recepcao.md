# Atendimento na recepção

## Contrato

O domínio continua sendo o registro de presença de um paciente ativo por uma
pessoa autorizada na unidade. Encontrar o paciente, abrir a confirmação e
gravar a presença são operações distintas. A busca e a consulta não modificam
presenças. O servidor aplica a autorização nas três operações.

| Entrada | Resposta e restrições |
| --- | --- |
| `GET /` | Painel autenticado com busca, ações permitidas e no máximo cinco registros recentes da unidade. Sem descrição de APIs ou contagens cumulativas repetidas. |
| `GET /attendance` | Busca sem prontuários, amostras ou paciente pré-selecionado. A consulta opcional `receipt` é um ID inteiro positivo. Só mostrar a confirmação se existir registro acessível. |
| `POST /patients/search` | `csrf_token` da sessão e `q` com até 120 caracteres. Busca existente por nome ou identificador com paginação de dez em dez. Pesquisa fora da URL. Ação de registrar presença apenas com biometria cadastrada e permissão de registro. |
| `GET /patients/<int:patient_id>/attendance` | Requer `patients:view` e `attendance:create`. ID de 1 a 2147483647. Recuperar no banco somente o paciente ativo, com biometria e dentro da unidade. Retornar 404 se indisponível, 403 para papel sem acesso. Auditar a leitura por ID sem identificar o paciente no texto do log. |
| `POST /attendance` | Manter token CSRF, ID, amostra de demonstração e observação opcional. Revalidar no servidor unidade, atividade, limites, biometria e proteção contra repetição. A leitura anterior não autoriza a gravação. Redirecionar após sucesso. Em erro, limpar a amostra e não trocar de paciente. A recusa de entrada manual em produção continua obrigatória. |
| `POST /patients/new` | Manter os campos, limites e validações. `next_action` opcional vale `attendance` ou vazio. Após salvar e auditar com sucesso, oferecer continuação para a confirmação do ID devolvido pelo servidor. A escolha não registra presença. Recusar qualquer destino diferente. |

`get_attendance_candidate(patient_id: int, *, viewer_unit_id: int | None)`
devolve `AttendanceCandidate | None`. Selecionar ID, nome, documento e prontuário
em uma única consulta parametrizada. Mascarar os identificadores antes de
renderizar. Não abrir foto nem modelo biométrico. A confirmação e o histórico
devem usar uma única regra de prévia do comprovante com reautenticação para
o registro exato. Nenhuma amostra volta no HTML, query, script ou armazenamento local.

## Interface e implementação

Uma busca comum ao painel, à lista e à presença. Trabalhar com formulários HTML,
sem novas dependências ou chamadas em segundo plano. Expor o essencial do cadastro
e agrupar campos opcionais em seções expansíveis. Em erros, revelar os campos
preenchidos para correção. A câmera continua sob ação explícita. Indicar a simulação
e ocultar o texto de amostra durante a digitação. Comunicar sucesso e erros às
tecnologias assistivas. Manter navegação por teclado e leitura em tela estreita.

Consolidar a camada HTTP duplicada nos módulos de resposta e acesso do Flask.
HTML com `status: str` e cookie opcional preserva o status, a política de câmera
e o cookie. Redirecionamentos 303 continuam filtrados. Permissão, CSRF e
reautenticação compartilham as mesmas verificações entre administração e
operação, com recusas auditadas. Manter MFA, regras de unidade, concessões,
aprovação dupla, criptografia e validações de produção. As rotinas opcionais
de inventário, pareceres e recuperação ficam fora do atendimento.

A câmera só pode transmitir com a seção de foto aberta e a página visível.
Ao recolher a seção, ocultar ou sair da página, parar as faixas e desvincular
o vídeo. Descartar também qualquer autorização atrasada, inclusive se a
seção já foi reaberta. A retomada exige outro clique. Preservar a foto já
capturada. Na tela estreita, os botões devem caber sem rolagem horizontal.

No cadastro, sinalizar nome, documento e amostra simulada como obrigatórios.
A edição preserva a amostra anterior quando o campo está vazio. Indicar o
mínimo de quatro caracteres do simulador e exibir erro no servidor quando
necessário. Identificar procedimentos na seção recolhida da lista.

## Verificação local da mudança

No ensaio com 60 pacientes fictícios com biometria simulada e sem presenças
anteriores, o cliente WSGI comparou a versão imediatamente anterior com a
nova versão. A sessão era de administrador. Medimos o corpo HTML sem
cabeçalhos e sem compressão, com uma leitura de aquecimento e 12 leituras
por tela. As aplicações usaram o mesmo servidor PostgreSQL local, em esquemas
de teste descartáveis. Os dados foram gerados para o ensaio.

| Tela | Antes | Depois |
| --- | ---: | ---: |
| Nomes enviados ao abrir Presença | 60 | 0 |
| HTML de Presença | 9.224 bytes | 3.388 bytes |
| HTML do Painel sem registros recentes | 6.403 bytes | 3.630 bytes |

A redução em Presença é de cerca de 63% nesse cenário. A medição cobre a
abertura da tela. Não mede o atendimento completo. A busca utiliza a lista
paginada existente. A ordenação alfabética ao abrir a lista sem filtro
ainda pode exigir a leitura dos nomes de toda a unidade.

Na verificação com perfil de recepção em Chromium sem janela, foram exercitados
login com autenticador, busca por nome com três resultados, seleção individual,
recusa e nova tentativa, comprovante com reautenticação e cadastro com
procedimento, sem presença automática. Em 320, 390, 600, 820, 1121 e 1380
pixels não foi detectado transbordamento horizontal da página nessas telas.
Os testes de câmera usam um fluxo simulado. O ensaio não inclui digital real.

Para repetir a regressão em banco descartável, siga o [guia de testes](qualidade-e-testes.md).
A suíte web cobre também a seleção após a primeira página, o escopo da
unidade, o perfil de auditoria e a ausência do campo manual em produção.

O teste de alteração de senha mantém o mesmo instante simulado ao gerar e
validar o TOTP. A passagem para o intervalo seguinte durante a verificação
da senha podia causar uma recusa intermitente no teste. A duração real do
código e os controles de repetição permanecem inalterados.

Resultado da revisão em 25/12/2026 — 523 casos Python aprovados, com 92%
de cobertura de linhas em `app`, e cinco casos JavaScript aprovados. A
execução foi dividida em grupos. Após estabilizar o teste de troca de senha,
os 53 casos do grupo afetado passaram em duas partes de 27 e 26. Os testes
de recusa de TOTP de outro intervalo e de reutilização passaram também em
execução separada. Flake8, Pyright para Windows e Linux, compilação,
dependências e configuração do Compose passaram.
