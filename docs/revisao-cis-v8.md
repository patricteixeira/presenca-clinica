# Presença Clínica · Revisão das 48 salvaguardas do CIS v8

**25 de dezembro de 2026 · Demonstração isolada com dados fictícios**

Foram revisadas as 48 salvaguardas anteriormente parciais. **18 passaram a
ter evidência no escopo da aplicação e 30 continuam parciais.** Manter a
restrição de demonstração local. Esta avaliação não certifica uma organização
nem autoriza coleta biométrica real.

A referência foi o [CIS Controls v8](https://www.cisecurity.org/controls/v8)
e a [especificação de avaliação da versão 8](https://cas8.docs.cisecurity.org/en/latest/).
Os 153 identificadores da [matriz](matriz-cis-v8.csv) coincidem com os das
18 seções da especificação. A última coluna preserva a classificação de
entrada. As outras 105 linhas conservaram a situação anterior.

| Escopo | Evidência local | Parcial | Externo | Governança | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Matriz anterior | 15 | 48 | 59 | 31 | 153 |
| Apenas os itens revistos, após a revisão | 18 | 30 | 0 | 0 | 48 |
| Matriz atual | 33 | 30 | 59 | 31 | 153 |

“Evidência local” identifica um controle observado no sistema, um ensaio
isolado ou, quando a salvaguarda pede um processo documentado, o procedimento
e seus critérios de revisão. Uma execução não estabelece uma série histórica.
Uma decisão de custódia, um canal disponível, a execução periódica e a
atribuição de responsáveis dependem também da organização. A coluna final
da tabela individual descreve o que verificar em uma instalação.

## Causas, correções e testes

O [contrato](contrato-cis-v8.md) descreve entradas, limites e recusas.
O [plano de operação](processos-cis-v8.md) contém o diagrama, inventários,
papéis e periodicidade. As mudanças que afetam a inicialização estão no
[guia de implantação](../DEPLOY.md).

| Causa e consequência | Controle introduzido | Evidência reproduzível |
| --- | --- | --- |
| O cadastro local podia continuar habilitado depois do término da autorização ou da desativação de uma unidade. | Conferência de titular, aprovação, vigência, papel e unidade. Revogação alcança sessão, recuperação e primeira aprovação pendente. | [Concessões](../tests/test_cis_controls.py) e [autenticação](../tests/test_auth_audit.py) |
| Uma ação podia concluir antes de confirmar sua trilha. Leituras administrativas ficavam sem evento. | Alterações de cadastro e elevação de permissão dependem do evento na mesma transação. A retirada emergencial de acesso permanece possível com auditoria indisponível. | [Limites HTTP, permissões e registro](../tests/test_web.py) |
| Uma interface de conector válida não identificava a versão aprovada. A instalação podia divergir do conjunto fixado. | Verificação de SHA-256 do módulo de produção e de versões no arranque. Menos utilitários na imagem e preparação com privilégios restritos. | [Inventário e conector sintético](../tests/test_cis_controls.py) |
| O dump sozinho não preservava os recibos. A cópia de um volume trocado podia ser íntegra e incompleta. Sessões antigas podiam voltar junto com os dados. | Conferência dos IDs ativos sob bloqueio, dump cifrado, autenticação dos arquivos e invalidação de acessos na recuperação. | [Concorrência](../tests/test_services.py), [falhas de recuperação](../tests/test_cis_recovery.py) e [procedimento](../scripts/BACKUP-RESTORE.md) |
| Registros ambíguos ou sem reteste dificultavam a decisão de liberar. | Dados externos com limite e rejeição de chaves duplicadas. Prazos e encerramento com causa e evidência. | [Critérios de correção](../SECURITY.md) e [testes de prazos](../tests/test_cis_controls.py) |

## Execução local

- Python 3.14.3 e PostgreSQL 18.3 temporário em loopback. **515 testes
  aprovados**, 35 a mais que na revisão anterior. Quatro grupos disjuntos
  de 362, 51, 51 e 51 testes. Cobertura combinada de linhas de `app` em 92%.
  Dois testes JavaScript de limpeza e retomada de sessão aprovados.
- Flake8, Pyright para Windows e Linux, compilação, `pip check` e configuração
  do Compose passaram. `pip-audit` não apontou ocorrências conhecidas nas
  consultas de `requirements.txt` e `requirements.lock`. O inventário de
  execução conferiu 21 versões. A imagem não foi construída nem executada
  nesta revisão porque o serviço Docker estava indisponível.
- PostgreSQL por TLS 1.3 com certificado de cliente. Recusas de autoridade
  de certificação, nome e identidade divergentes. Em base separada, o papel
  web limitado conseguiu registrar e anonimizar o atendimento sem receber
  permissão de exclusão do histórico ou alteração da trilha. A conferência de
  contas detectou uma concessão sem conta e uma conta sem concessão.
- Ensaio com `pg_dump`, `verify` e `pg_restore` reais em dois bancos no
  mesmo servidor e volumes distintos. A origem tinha uma pessoa fictícia,
  um recibo e uma conta com MFA. Certificados diferentes para a cópia
  somente leitura e a restauração. Validados login, TOTP, trilha, leitura
  do recibo e ausência de sessão, aprovações e janelas temporárias herdadas.
  No último ensaio, as tarefas mediram 0,230 s, 0,003 s e 0,441 s. O volume
  mínimo não permite estimar a janela de manutenção em produção.
- O temporizador foi revisado como arquivo de configuração. Nenhum serviço
  ou agendamento foi instalado. Não foram exercitados o leitor, o SDK,
  o canal de captura, o destino remoto de cópias ou o monitoramento externo.

Para repetir a suíte, configure um banco descartável e as dependências do
[guia de testes](qualidade-e-testes.md). Os comandos abaixo separam o recorte
CIS, a regressão completa e as verificações locais. O ensaio real de cópia
requer o ambiente do [procedimento de recuperação](../scripts/BACKUP-RESTORE.md).
Os testes unitários isolam os clientes externos.

```text
python -m pytest -q tests -k "cis_ or SecurityEvidenceTests"
python -m coverage run --source=app -m pytest -q tests
python -m coverage report
node --test tests/session-cleanup.test.mjs
python -m scripts.review_inventory
```

## Resultado por salvaguarda

| CIS v8 | Situação | Tema | Evidência e limite | Validação da instalação |
| --- | --- | --- | --- | --- |
| 1.1 | Parcial | Inventário de equipamentos | review_inventory confere identificação, endereço, hardware, titular, departamento, autorização e revisão de ativos. | Confrontar semestralmente o inventário restrito com os equipamentos, inclusive o sensor e o gestor de dispositivos. |
| 2.1 | Parcial | Catálogo de software | Inventário automático de versões Python e conferência de instalação, finalidade, fornecedor e versão por ativo. | Incluir SO, navegadores, imagens, SDK e softwares de todas as estações. Conferir no mínimo a cada semestre. |
| 2.2 | Parcial | Suporte dos componentes | O validador cobra revisão de suporte em 30 dias, fim de suporte e exceção com mitigação, aceite e validade. | Obter ciclos reais dos fornecedores, aprovar exceções e bloquear componentes sem suporte na instalação. |
| 2.4 | Parcial | Inventário automatizado | O comando review_inventory compara o ambiente Python instalado com os pinos. A CI prevê a verificação dentro da imagem. | Executar nos servidores e integrar a coleta automática de estações e bibliotecas nativas. |
| 2.6 | Parcial | Bibliotecas permitidas | Instalação por versão e hash. A aplicação exige o SHA-256 do adaptador antes do import em produção e recusa desvio de versão do lock. | A política do SO deve restringir as bibliotecas nativas e as dependências transitivas do SDK. Revisar semestralmente. |
| 2.7 | Parcial | Scripts permitidos | Scripts do navegador limitados por CSP. Adaptador de produção com arquivo aprovado e imagem com comandos enumerados e raiz somente leitura. | Controlar a execução e a assinatura de scripts nos hosts e estações. Rever em até seis meses. |
| 3.1 | Parcial | Gestão dos dados | processos-cis-v8 define classificação, papéis de custódia, finalidade, ciclo e descarte por classe de dado. review_retention mede as faixas. | Formalizar responsáveis, prazos clínicos, justificativas e descarte de mídia na instalação. |
| 3.2 | Evidência local | Inventário dos dados | O inventário do sistema identifica cadastros, biometria, arquivos, acessos, logs e cópias com seus fluxos e custódia. | Atualizar anualmente e ao acrescentar qualquer integração. Abranger também destinatários externos da instalação. |
| 3.3 | Parcial | Listas de acesso | Papéis e unidade cruzados com autorização vigente. Grants limitam escrita em presença e trilha. Comprovantes criados com permissão restrita. | Validar ACL efetiva em volumes, cofre, arquivos de concessões e backups. Impedir escrita pelo serviço nos inventários. |
| 3.5 | Parcial | Descarte seguro | Anonimização e descarte lógico transacionais, conferência de pendências e limpeza de acessos na restauração. | Provar descarte por ciclo de retenção nas cópias, no SO e no sensor. Desvincular arquivos não prova eliminação de mídia. |
| 3.10 | Parcial | Proteção em trânsito | mTLS, validação de CA e nome para PostgreSQL e transferências. Cópia e recuperação reais por TLS 1.3 em laboratório. | Conferir todos os saltos do terminador, canal de captura e transporte de cópias no ambiente final. |
| 3.11 | Parcial | Cifra em repouso | DPAPI ou AES-GCM para campos e recibos. recovery_set cifra o dump durante a geração e autentica o conjunto. | Cifrar volumes, arquivos temporários, índices, metadados e cópias. Comprovar custódia separada das chaves. |
| 3.12 | Parcial | Separação por sensibilidade | Conta de execução separada, aplicação sem credenciais de backup e restauração em destino distinto. A política liga conta, papel e unidade. | Confirmar segregação física ou lógica dos dados por classe, rede, terminal e ambiente. |
| 3.14 | Evidência local | Registro de leituras sensíveis | Leituras clínicas, de comprovante, de auditoria e da lista de contas registradas. Escrita clínica e evento revertem juntos. Testes cis_patient_write e cis_sensitive_user_reads. | Integrar a auditoria de acesso direto ao banco, arquivos e mídias quando existirem outros canais. |
| 4.1 | Evidência local | Configuração segura | Contrato de configuração versionado, modelo de ambiente e validações de entrada, credenciais, controle de acesso e dependências. Revisão anual e por alteração. | Reaplicar o perfil documentado e registrar desvios da configuração de cada ativo implantado. |
| 4.3 | Parcial | Bloqueio por inatividade | Sessão e limpeza local já existiam. test_cis_idle_limit_mobile verifica máximo de 2 minutos no perfil móvel e 15 no geral. | Aplicar o bloqueio do SO via gestão de terminais. A aplicação não bloqueia a área de trabalho. |
| 4.6 | Parcial | Administração segura | Ações administrativas exigem MFA, reautenticação, concessão e postura de terminal. O acesso web de produção exige canal privado. | Validar gestão segura do host, rede, console do banco, contas técnicas e cofre. |
| 4.8 | Parcial | Remoção de serviços ociosos | Retirada a instalação do curl da imagem. Sonda usa a biblioteca padrão. Preparação e execução sem capacidades adicionais. | Construir a imagem, revisar serviços ativos e remover componentes desnecessários do SO e das estações. |
| 5.1 | Parcial | Inventário de contas | Arquivo de concessões com titular, setor, login, datas, pedido e aprovação. Reconciliação com contas ativas e revisão em menos de 90 dias. | Validar cadastros e desligamentos contra fonte de pessoal e comprovar revisões trimestrais. |
| 5.2 | Parcial | Senhas exclusivas | MFA, mínimo de 12 caracteres, listas locais e recusa de reutilização imediata na troca. Segredos distintos para operação e recuperação. | Aplicar gerenciador de senhas e exclusividade entre sistemas. Não coletar senhas de outros serviços. |
| 5.5 | Parcial | Inventário de identidades técnicas | O inventário técnico exige ativo, conta, departamento, finalidade, autorização e revisão menor que 90 dias. | Conciliar contas do servidor, banco, cópias, monitoramento, cofre e leitor a cada trimestre. |
| 5.6 | Parcial | Gestão central de contas | Gestão local em /users limitada pelo inventário de concessões mantido fora do processo web. | Conectar o diretório corporativo e sincronizar o ciclo de todas as identidades, inclusive serviços. |
| 6.1 | Evidência local | Concessão de acesso | Produção exige concessão válida com aprovação, pedido, prazo, papel e unidade para criar ou alterar acesso. Concessão e evento web são transacionais. | Atestar a origem das aprovações e proteger o publicador do inventário. Repetir admissão e mudança de papel. |
| 6.2 | Evidência local | Revogação de acesso | Troca de perfil ou inativação revoga sessões. Retirada da concessão alcança a próxima requisição e a consulta periódica da aba. Desativar unidade limpa acessos temporários. | Medir propagação a partir do desligamento na fonte real e revisar os demais sistemas. |
| 6.6 | Evidência local | Sistemas de identidade | Inventário de autenticação e autorização do projeto em processos-cis-v8 inclui interfaces, contas técnicas e operadores de recuperação. | Completar instâncias com diretório, cofre, suporte e leitor da organização. Revisar pelo menos anualmente. |
| 6.7 | Parcial | Controle central de permissão | A política de acesso compartilhada limita a matriz ROLE_PERMISSIONS e os filtros por unidade. Não concede acesso por si só. | Provar controle unificado no diretório ou SSO para todos os ativos compatíveis. |
| 7.1 | Evidência local | Gestão de vulnerabilidades | SECURITY.md e processos-cis-v8 definem entrada, classificação, atribuição, tratamento, reteste e revisão anual ou por mudança. | Validar os canais e vincular o processo aos ativos da instalação. |
| 7.2 | Evidência local | Processo de correção | Prazos por risco e revisão mensal definidos. review_findings calcula tempos, vencimentos e bloqueios com dados sintéticos. | Executar mensalmente com registros reais, incluindo exceções e aprovações restritas. |
| 7.4 | Parcial | Atualizações da aplicação | Dependabot semanal, CI diária, hashes e teste de equivalência das versões instaladas. Nenhuma atualização é distribuída automaticamente aos terminais. | Habilitar o serviço remoto e implantar correções homologadas com controle de versão e retorno. |
| 7.7 | Parcial | Tratamento dos achados | Correções reproduzidas em testes. review_findings detecta pendência crítica ou alta e excedente de prazo. A resolução local não prova implantação. | Verificar correções em cada ativo, registrar datas e reavaliar ao menos mensalmente. |
| 8.1 | Evidência local | Gestão de registros | Política de eventos, minimização, retenção técnica, acesso, revisão, preservação e tratamento de interrupções em processos-cis-v8. | Aprovar a política de custódia e testar o coletor e a capacidade antes do uso real. |
| 8.7 | Evidência local | Registro das requisições web | Em produção, logs JSON identificam método, rota normalizada, resultado, tempo e request_id. Consulta e conteúdo de formulários ficam de fora. | Aplicar a mesma minimização no terminador e nos demais serviços que registrem requisições. |
| 11.1 | Evidência local | Recuperação documentada | Procedimento de recuperação inclui escopo, prioridade, custódia, ordem, verificação, critérios de parada e exercício local com MFA. | Validar objetivos de perda e tempo com o responsável da operação. Revisar anualmente e após mudanças. |
| 11.2 | Parcial | Cópias automáticas | Cópia sob bloqueio com pg_dump cifrado e acervo autenticado com conferência dos IDs ativos. Timer diário do systemd fornecido. Ensaio local executado manualmente. | Ativar o agendador em host autorizado, garantir mídia cifrada isolada e testar entrega de alertas quando falhar. |
| 11.5 | Evidência local | Teste de restauração | Restauração de uma base sintética em outro banco e outro volume. Verificados MFA, trilha, recibo e invalidação de acessos antigos. | Repetir ao menos trimestralmente com amostra autorizada em infraestrutura separada e registrar tempos e perdas. |
| 12.2 | Parcial | Desenho de rede | Arquitetura separa conector, aplicação, banco e recuperação. Compose publica apenas a porta web em loopback. Testes verificam certificado e indisponibilidade. | Validar segmentação, restrições de saída, disponibilidade e recuperação da rede real. |
| 12.4 | Evidência local | Diagrama de arquitetura | Diagrama lógico e fronteiras de confiança em processos-cis-v8 com responsáveis e revisão anual ou por mudança. | Vincular ao inventário privado de sub-redes, ativos e endereços da instalação. Não publicar esses detalhes. |
| 13.10 | Evidência local | Filtro da camada de aplicação | A aplicação filtra métodos, conteúdo, tamanho, origem e parâmetros. Recusa corpo em GET e HEAD e codificação não suportada. test_cis_filter_content_encoding_and_body. | Validar filtragem equivalente em intermediários e serviços adicionais. |
| 16.1 | Evidência local | Engenharia segura | Contrato, revisão, capacitação, tratamento de dependências, testes e critérios de entrega definidos. Esta revisão seguiu a sequência especificação, teste e correção. | Registrar capacitação e revisões da equipe que assumir a distribuição. |
| 16.2 | Parcial | Recepção de relatos | Canal reservado, campos mínimos, triagem e métricas em SECURITY.md e review_findings. Rejeição de relato incompleto e reteste sem evidência. | Habilitar o recebimento privado de terceiros e testar atribuição, acompanhamento e resposta no canal real. |
| 16.3 | Evidência local | Análise de causa | Registro de causas relaciona falhas de autorização, auditoria, recuperação e entrega aos efeitos e regressões. O fechamento exige causa, versão e reteste. | Repetir a análise em cada achado e guardar evidência do ambiente afetado. |
| 16.5 | Parcial | Componentes confiáveis | Instalação por hashes, comparação de versões e auditoria de dependências. Adaptador exige origem e resumo aprovados em produção. | Homologar imagem, pacotes do SO, drivers e SDK e conferir a procedência dos binários entregues. |
| 16.7 | Parcial | Modelo de configuração segura | Compose reforçado, versão instalada conferida e requisitos de produção testáveis. Nenhum perfil de host foi atestado. | Aplicar e testar os benchmarks adequados ao SO, banco, contêiner e fornecedor de infraestrutura. |
| 16.8 | Parcial | Isolamento de ambientes | A proteção separa carga fictícia, teste, chaves e privilégios. Cópia de ensaio exige base de outro nome e diretório novo. | Isolar hosts, credenciais, rede e volumes. O teste local usou bases diferentes no mesmo cluster. |
| 17.3 | Parcial | Processo de comunicação | Canal principal e alternativo por função, conteúdo mínimo, janela de comunicação e escalonamento descritos para os operadores. | Publicar aos usuários internos, nomear plantões e provar entrega pelos dois canais reais. |
| 17.4 | Evidência local | Tratamento de incidentes | Roteiro define coordenação, contenção, preservação, avaliação de obrigações, comunicação e retorno seguro. Ensaios de recuperação no laboratório. | Atribuir nomes, validar obrigações da instalação e exercitar o plano com a equipe. |
| 17.9 | Evidência local | Critérios de incidente | Critérios separam evento, desvio, incidente e emergência. Prazos, gatilhos e exemplos documentados para a aplicação. | Correlacionar alertas com tráfego real e aprovar limites operacionais, com revisão anual. |
| 18.4 | Parcial | Eficácia dos controles | Regressões locais, exercício de recuperação e roteiro de validação posterior a avaliação independente. | Após avaliação autorizada, comprovar os controles no ambiente de destino e retestar os ajustes. |
