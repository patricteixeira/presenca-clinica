# Os oito requisitos parciais do ASVS L3

**Presença Clínica · 24 de dezembro de 2026 · Revisão complementar**

Os oito controles receberam mudanças e testes locais. Quatro passaram a ter evidência local suficiente para a responsabilidade atual da aplicação. Quatro continuam parciais. Nenhum desses oito exige a presença de um leitor físico para testar as regras atuais. O conector do leitor, quando existir, terá de passar por validação própria.

[Resultado L3 acumulado](aceite-l3.md) · [Matriz por requisito](matriz-asvs-5.csv) · [Contrato](contrato-controles-l3.md) · [Implantação](../DEPLOY.md)

A referência usada foi o [ASVS 5.0.0 oficial](https://asvs.owasp.org/downloads/). Para reproduzir o recorte, filtre `Situação antes da revisão complementar` por `Parcial` na matriz. Essa coluna registra somente este lote. O campo `Situação inicial` mantém o histórico da primeira avaliação.

| Requisito | Resultado | O que mudou para o operador ou para a implantação |
| --- | --- | --- |
| 6.3.8 · Falhas de autenticação | Parcial | Mensagens genéricas e processamento uniforme dos fatores, sem devolver o nome informado. |
| 6.5.8 · Hora do TOTP | Evidência local | O banco autenticado fornece a hora em produção. Diferença superior a cinco segundos impede a confirmação. |
| 8.4.2 · Administração | Parcial | O servidor exige uma avaliação recente do computador vinculada ao usuário e ao certificado. |
| 11.2.4 · Operações criptográficas | Parcial | A verificação percorre todas as reservas e todos os eventos da trilha. |
| 11.7.2 · Dados em processamento | Evidência local | O sistema abre somente os campos necessários à etapa atual. |
| 12.3.5 · Comunicação interna | Evidência local | Aplicação e ferramentas de cópia exigem material de cliente e verificam o PostgreSQL. |
| 14.2.7 · Retenção | Parcial | A revisão separa os prazos e a limpeza técnica alcança também os tokens de configuração. |
| 15.4.4 · Capacidade de atendimento | Evidência local | Limites de concorrência impedem que as escritas ocupem todas as vagas do processo. |

## 6.3.8 · Evitar identificação de contas em respostas de falha

O login consultava a unidade separadamente e repetia o nome no formulário. Na recuperação, a ausência de autorização interrompia o fluxo antes da conferência dos fatores. A consulta de login agora verifica usuário, atividade, unidade e prazo de acesso no banco. Tanto a ausência de conta elegível quanto a senha incorreta passam pela verificação de senha e pelo fluxo de falha. O retorno não repete o nome. O cadastro de contas continua restrito à administração.

Com entrada válida em formato, a recuperação faz a conferência TOTP e percorre dez posições de reserva mesmo quando faltam a autorização ou códigos disponíveis. Valores de preenchimento nunca podem autorizar uma troca. Os limites por titular e origem continuam ativos. A resposta de falha da recuperação é genérica. A orientação de referência é a [folha de autenticação do OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html).

**Evidência.** `test_controls_failed_login_does_not_echo_account` e `test_controls_recovery_checks_all_slots_even_without_grant` verificam respostas e contagem de operações. O fluxo bem-sucedido permanece coberto por `test_l3_recovery_requires_both_factors_and_consumes_grant`.

**Limite.** Estrutura equivalente não comprova a mesma latência de ponta a ponta. Parâmetros legados de senha, escrita de aviso, carga, banco, rede e proxy podem alterar o tempo. Falta validação independente no ambiente de destino.

## 6.5.8 · Usar hora confiável no autenticador

Cadastro do segundo fator, verificação e recuperação usam a mesma seleção de hora. Em produção, a aplicação lê `clock_timestamp()` via PostgreSQL autenticado. Usa o instante do banco se a diferença para a aplicação for até cinco segundos. Valores inválidos, falha da referência ou diferença excessiva resultam em indisponibilidade, sem aceitar hora do cliente ou ampliar a janela de 30 segundos. O contador consumido continua persistente. A demonstração usa o relógio local.

**Evidência.** `test_controls_database_time_required_in_production`, `test_controls_clock_rejects_skew_and_nonfinite_values` e `test_controls_clock_unavailability_fails_closed`. Houve ainda cadastro real de TOTP de teste pela aplicação usando o relógio do banco autenticado.

**Implantação.** Os dois relógios do laboratório compartilham o host. Sincronizar e monitorar as máquinas reais com uma fonte autorizada. A comparação sozinha não detecta dois relógios igualmente incorretos.

## 8.4.2 · Verificação contínua do terminal administrativo

O conector informa o certificado que já validou. O servidor vincula sua impressão SHA-256 ao contexto da sessão e consulta a política de postura em cada acesso privilegiado. Exige titular correspondente, equipamento gerenciado, disco protegido, atualizações em dia e avaliação com até cinco minutos. O controle alcança o administrador ao acessar pacientes, inclusive na configuração de MFA. O encerramento da sessão permanece disponível. O bloqueio por postura não substitui as permissões nem a reautenticação.

**Evidência.** `test_controls_device_identity_requires_verified_gateway`, `test_controls_device_posture_is_live_and_bound`, `test_controls_admin_scope_requires_live_attestation` e `test_controls_private_gateway_overwrites_untrusted_headers`. Em uma sessão com certificado temporário, a retirada da autorização de postura produziu 403 na consulta de pacientes e na administração. O laboratório simulou o terminador pela interface WSGI, sem confiar em um cabeçalho HTTP enviado diretamente pelo navegador.

**Limite.** A instalação precisa de uma autoridade certificadora, validação da cadeia e revogação no conector e gestor que realmente avalie o dispositivo. O arquivo local é a interface de consumo da política. O teste não comprova a saúde física de um computador ou o funcionamento do terminador real. O autenticador de hardware do profissional, previsto em 6.3.3, é outra exigência.

## 11.2.4 · Comparações e processamento de verificadores

A comparação de verificadores usa `hmac.compare_digest`. Há dez verificações para as reservas, com preenchimento de posições consumidas. A retirada de uma reserva compara o conjunto inteiro e só aceita um resultado único. A auditoria calcula e compara os encadeamentos de todos os eventos antes de devolver a conclusão, mesmo quando o primeiro registro diverge.

**Evidência.** `test_controls_audit_verification_covers_entire_chain` e os testes de MFA e recuperação conferem o percurso e a decisão final. A [documentação de compare_digest](https://docs.python.org/3/library/hmac.html#hmac.compare_digest) delimita o que a primitiva oferece.

**Limite.** O percurso da aplicação não fornece uma garantia global de tempo constante do interpretador, do sistema operacional ou das bibliotecas criptográficas. O aceite requer garantias e avaliação dos componentes efetivamente implantados. Não se atribui essa garantia à medição de desempenho da aplicação.

## 11.7.2 · Abrir o mínimo de dados

As verificações de unidade e revisão de cadastro usam identificadores e estado. O histórico e a ficha usam projeções próprias. A consulta do modelo de digital ocorre sob bloqueio do paciente. A confirmação bem-sucedida libera a consulta do nome, documento e prontuário necessários ao comprovante. As telas não recebem o modelo. As listagens de usuários deixam de consultar o hash da senha. A verificação de reserva não abre a semente TOTP e o fluxo TOTP não carrega os hashes de reserva. Objetos sensíveis deixam de expor conteúdo na representação automática.

**Evidência.** `test_controls_history_and_attendance_use_minimal_fields`, `test_controls_backup_path_never_opens_totp`, `test_controls_totp_does_not_read_backup_hashes` e `test_controls_transient_secrets_not_in_repr`. A regressão da anonimização protege a diferença entre campo apagado e campo omitido pela consulta.

**Implantação.** A gravação permanece cifrada. Confirmar proteção contra despejos de memória e diagnóstico do SDK. O código não promete zerar todas as cópias temporárias geradas pelo interpretador. Criptografia integral da RAM é o requisito separado 11.7.1.

## 12.3.5 · Autenticação entre serviços

A conexão da aplicação, da preparação e das ferramentas de cópia exige em produção CA, certificado e chave do cliente, `sslmode=verify-full`, `sslcertmode=require` e TLS 1.2 ou posterior. O banco deve validar a identidade do cliente. A exigência no libpq, sozinha, não substitui a [regra de certificado no servidor](https://www.postgresql.org/docs/18/auth-cert.html). A entrada de produção usa um conector WSGI nativo autenticado ou socket Unix privado com terminador local. O modo de demonstração em loopback foi preservado.

**Evidência.** `test_controls_mtls_is_mandatory`, `test_controls_waitress_production_requires_private_socket`, `test_controls_native_wsgi_validates_runtime` e testes de transferência. No PostgreSQL 18 descartável, a regra `hostssl` com método `cert` aceitou a conta com certificado correspondente e recusou outro titular emitido pela mesma CA. O processo Python negociou TLS 1.3. O cliente psql também confirmou a identidade da conta usando as opções de transferência. Não foram utilizados certificados de produção.

**Implantação.** Validar permissões do socket, chaves individuais, rotação, revogação e ausência de regras alternativas no destino. Não houve execução do nginx Linux ou do conector Windows real. A futura comunicação com o leitor deve receber sua própria autenticação.

## 14.2.7 · Retenção de dados e limpeza

A rotina técnica inclui sessões expiradas, tentativas vencidas, autorizações, votos, cotas diárias, avisos e desafios de configuração. A consulta agrega cadastros e presenças, comprovantes e auditoria com prazos independentes. Não lista pacientes nem abre arquivos. A opção de limpeza utiliza os limites técnicos internos, independentemente dos dias solicitados para contagem.

**Evidência.** `test_controls_cleanup_keeps_only_live_setup_tokens` executa a limpeza duas vezes e preserva o token válido. `test_controls_retention_uses_separate_clocks` verifica cortes distintos e recusa dias inválidos. O ensaio de anonimização preserva o histórico operacional.

**Limite.** A organização ainda precisa definir prazos por finalidade, exceções, suspensão do descarte e tratamento de backups. A aplicação oferece revisão e anonimização autorizada. A tarefa técnica não executa descarte automático de registros clínicos. Configurar o [agendamento](dados-e-privacidade.md) no ambiente responsável.

## 15.4.4 · Capacidade compartilhada

Com oito threads do Waitress, cada processo admite quatro operações classificadas como caras, até duas simultâneas por origem. A regra inclui escritas, ficha de frequência, configuração de MFA e auditoria. Ao atingir o limite, o pedido recebe 503 com `Retry-After`. A finalização da requisição libera a vaga, inclusive em exceção. O pool de produção deve ter pelo menos dez conexões. As transações de paciente podem manter uma conexão reservada enquanto usam outra.

**Evidência.** `test_controls_capacity_is_shared_and_released` verifica limites em paralelo. `test_controls_concurrency_preserves_capacity_for_reads` mantém duas requisições simultâneas em execução, confirma a recusa da terceira e a resposta 200 da consulta de saúde. `test_controls_backpressure_keeps_reads_available` verifica consulta do painel e recuperação depois de erro. São testes funcionais controlados.

**Implantação.** Os limites são locais ao processo. O gateway precisa dimensionar filas, origens que compartilham endereço, número de réplicas e tráfego real. Não há garantia de ordem global de atendimento ou de latência do leitor.

## Verificação da entrega

A suíte passou em quatro conjuntos disjuntos de 309, 48, 47 e 47 testes, num total de **451 aprovados**, com **24 novos** e **92% de cobertura de linhas** da aplicação. Flake8 e Pyright para Linux e Windows passaram. Compilação, pip check e validação da configuração Compose passaram. O pip-audit não indicou vulnerabilidades conhecidas no arquivo de dependências consultado. Cobertura de código não representa percentual de conformidade.

Com as dependências e o PostgreSQL de testes do [README](../README.md), execute `python -m pytest -q tests -k controls_` para o recorte e `python -m pytest -q tests` para a suíte. Os ensaios de certificados usaram infraestrutura temporária separada da suíte. Os parâmetros de produção foram exercitados por componente. Não houve certificação, acesso a dados clínicos reais ou implantação externa.
