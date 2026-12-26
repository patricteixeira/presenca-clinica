# Presença Clínica · Revisão dos 24 controles L1 e L2

**9 passaram a ter evidência local e 15 continuam parciais.** Avaliação da demonstração com PostgreSQL isolado, contas sintéticas e simulador biométrico. A decisão continua sendo usar apenas dados fictícios em máquina isolada. Uso clínico depende da homologação das integrações, do leitor e da operação. Esta avaliação não certifica conformidade.

Conferi os IDs e níveis com o [catálogo oficial do ASVS 5.0.0](https://asvs.owasp.org/downloads/). Na [matriz de rastreabilidade](matriz-asvs-5.csv), filtre `Situação antes da revisão L1/L2` por `Parcial`. As colunas de situação inicial e de revisão L3 permanecem independentes. O [contrato](contrato-controles-l1-l2.md) define entradas, saídas e restrições.

| Escopo | Evidência local | Parcial | Externo | Não aplicável | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| L1 | 53 | 2 | 3 | 12 | 70 |
| L2 exclusivo | 98 | 13 | 12 | 60 | 183 |
| L1 e L2 | 151 | 15 | 15 | 72 | 253 |
| L3 exclusivo | 58 | 4 | 10 | 20 | 92 |
| Total | 209 | 19 | 25 | 92 | 345 |

A última coluna abaixo distingue evidências ainda indispensáveis nos itens parciais de testes a repetir por ocasião de mudanças nos itens com evidência local. Os nomes abreviados de testes são trechos pesquisáveis nos arquivos em `tests/`.

| Requisito | Situação | Controle | O que foi verificado | Critério para a implantação |
| --- | --- | --- | --- | --- |
| V1.4.1 | Evidência local | Limites da memória nativa | DPAPI recusa entrada acima de 1 MiB, saída excessiva e ponteiro nulo com comprimento positivo. Leitura do comprovante limitada a 256 KiB. Testes l12_dpapi_size e l12_inventory. | Repetir com os buffers do SDK quando existir. |
| V1.4.3 | Evidência local | Liberação de recursos | Saída DPAPI limpa, liberada e invalidada em finally. O teste l12_dpapi_output força falha de conversão. l12_disk e l12_migration conferem limpeza dos arquivos. | Repetir conectar, capturar, cancelar e desconectar com o leitor físico. |
| V2.3.3 | Parcial | Transações de negócio | Uma conexão cobre bloqueio, presença, vínculo, evento e limpeza de tentativas. Anonimização e histórico revertem juntos. Ensaios l12_independent_reader, l12_audit_failure, l12_removal e l12_stage_collision. | O volume fica fora do COMMIT SQL. Ensaiar perda do volume e interrupção no COMMIT com a instalação real. Reconciliar pelo check_receipts. |
| V4.1.3 | Parcial | Confiança no intermediário | A produção rejeita APP_TRUST_PROXY_HEADERS. O adaptador privado descarta encaminhamentos genéricos. Testes l12_key_policy e controls_private_gateway. | Comprovar que o terminador substitui os três campos privados e que só ele acessa o socket. |
| V6.2.4 | Parcial | Senhas frequentes | Verifica 3.000 resumos únicos, origem declarada, política 12 a 128, integridade e validade. Testes l12_lists com conjuntos sintéticos. | Receber do fornecedor a lista classificada por frequência, compatível com a política, e validar sua atualização. |
| V6.2.12 | Parcial | Senhas comprometidas | Lista separada obrigatória e verificada em produção. Consulta local nos fluxos de senha. Os testes l12_lists cobrem as duas fontes e a expiração em execução. | Validar cobertura e procedência da fonte externa de comprometimentos e distribuir atualizações pelo canal confiável. |
| V6.4.3 | Evidência local | Recuperação sem dispensar MFA | Autorização auditada e temporária. Exige TOTP e reserva de uso único. Testes l12_recovery_grant e l3_recovery_requires_both_factors. | Repetir ao integrar outro fator ou provedor de identidade. |
| V6.4.4 | Parcial | Perda do segundo fator | Cadastro, autorização e votos registram confirmação presencial com o responsável. Em produção dois aprovadores distintos revogam o fator. Testes l12_enrollment e de aprovação L3. | Verificar a prova de identidade e a entrega de acesso no serviço de identidade da instalação. O software só registra a declaração. |
| V11.2.3 | Parcial | Força das primitivas | Exige chave de 32 bytes codificada em 64 hexadecimais, com filtro de padrões triviais. Testes l12_key_policy e de envelope AES-256. Formato não mede entropia. | Atestar entropia, algoritmos e chaves da infraestrutura TLS, do cofre e do SDK instalado. |
| V11.6.1 | Parcial | Geração e uso de chaves | Geração local por secrets. Não há geração automática em produção. Testes l12_secret_file e inventário criptográfico. Os testes TLS usaram uma CA efêmera. | Verificar gerador, política e assinaturas da PKI e do cofre definitivos. |
| V12.3.2 | Evidência local | Validação de certificados | Cliente PostgreSQL e comandos exigem verify-full. Laboratório TLS 1.3 com sucesso, recusa de CA não confiável, nome incorreto e identidade cliente divergente. | Repetir a bateria na CA final e a cada troca de certificados. |
| V13.2.1 | Evidência local | Autenticação de serviço | mTLS com conta exclusiva, sem desafio de senha nem credenciais no DSN. Testes l12_service_rejects, l12_no_static e conexão com regra cert no PostgreSQL isolado. | Na implantação exigir regra cert no servidor e testar o canal de captura quando integrado. |
| V13.2.2 | Parcial | Privilégios de serviço | Web sem exclusão de presença nem escrita da revisão. UPDATE de presença restrito a duas colunas. Testes l12_runtime_grants e papel restrito no PostgreSQL. | Conferir grupos, contas de SO, permissões do volume e agente do leitor na instalação. |
| V13.2.3 | Evidência local | Contas padrão | DSN de produção e transferência rejeitam root, postgres, admin e senha incorporada. Testes l12_no_static e l12_service_rejects. | Manter identidades próprias por serviço e repetir a validação nas integrações futuras. |
| V13.3.1 | Parcial | Gestão de segredos | APP_SECRET_KEY_FILE aceita arquivo externo privado ou usa a injeção existente. Recusa fontes ambíguas. Testes l12_secret_file e l12_inputs_outside. | Provar criação, distribuição, rotação, revogação e descarte no cofre. O acréscimo L3 exige proteção em hardware. |
| V13.3.2 | Parcial | Acesso aos segredos | Web recusa credenciais de preparação ou teste. Montagem validada por tipo, caminho, tamanho e modo POSIX. Transferência recebe ambiente filtrado. | Conferir identidades, ACL do Windows ou do host, autorização do cofre e eventos de acesso. |
| V13.4.5 | Evidência local | Sondas internas | Em produção /health e /readyz exigem certificado validado da lista de monitoramento. /__flask_health retorna 404. Teste l12_monitoring. | Cadastrar apenas os certificados do coletor e confirmar a exclusão das sondas da borda pública. |
| V14.2.2 | Parcial | Caches intermediários | A aplicação força no-store para navegador, intermediário e CDN, inclusive em 503. Testes l12_unavailable_database e de cabeçalhos HTTP. | Confirmar ausência de retenção no balanceador, terminador e caches da implantação. |
| V14.2.4 | Parcial | Proteção por classe de dado | Leitura cruza número autenticado com o registro autorizado. Anonimização transacional, revisão de prazos e conferência offline. Testes l12_receipt_is_bound e l12_inventory. | Aplicar a política aprovada de retenção e descarte aos volumes, impressões, backups e equipamento. |
| V14.3.1 | Evidência local | Limpeza do cliente | DOM e título descartados na saída, restauração e expiração. A aba consulta revogação sem renovar a sessão. Testes session-cleanup.test.mjs e l12_revocation_check. | Repetir nos navegadores e terminais homologados, inclusive suspensão sem rede. |
| V15.2.1 | Parcial | Prazos de atualização | CI diária e por alteração. Bloqueio por alerta e conferência de equivalência dos dois locks. l12_package_inventory e pip-audit nos dois conjuntos Python. | Conferir histórico de alertas, imagem executada, SO e SDK contra os prazos do SECURITY.md. |
| V16.2.4 | Parcial | Correlação dos eventos | request_id gerado no servidor, preservado na resposta, no log JSON e no evento autenticado. l12_audit_correlates e l12_audit_failure. | Validar ingestão, consulta cruzada e alertas no processador de logs da instalação. |
| V16.4.2 | Parcial | Proteção da trilha | Web só consulta a revisão. Gatilho de função restrita avança a revisão. HMAC e permissões verificados com a conta de execução e testes de auditoria. | Provar retenção independente, acesso mínimo e imutabilidade fora do domínio do proprietário do banco. |
| V16.5.2 | Evidência local | Indisponibilidade segura | Falha de conexão gera 503 genérico. l12_connection_lost fecha a conexão durante a confirmação e valida nova tentativa. l12_disk e testes do conector cobrem falhas de E/S. | Repetir a perda de dependências no ambiente de implantação, incluindo desconexão do sensor. |

## Limites relevantes para a decisão de uso

**Dados e atomicidade.** A confirmação usa uma única conexão do serviço, frente a quatro solicitações no teste anterior. O número mede aquisições do pool, sem estimar ganho de latência. Um segundo leitor da base não observa a presença antes da conclusão. Uma queda entre a persistência do arquivo e a confirmação do PostgreSQL ainda pode deixar um arquivo cifrado sem vínculo. Um volume separado não participa da transação SQL. Na dúvida sobre o resultado do COMMIT, a aplicação preserva o arquivo e a equipe verifica as [contagens do acervo](dados-e-privacidade.md) antes de reabrir ou repetir o atendimento.

**Recuperação.** Para iniciar a recuperação por esquecimento, o administrador reautenticado declara ter conferido o titular e concede uma janela de 15 minutos. O titular usa o autenticador e um código de reserva. A perda do fator é um fluxo separado com dois administradores designados em produção. A confirmação presencial é responsabilidade de quem confere a identidade. Os testes garantem que o sistema exija e registre a declaração.

**Operação externa.** Os arquivos de teste não contêm senhas vazadas. O serviço verifica formato, integridade, atualização e presença de cada fonte, mas precisa de uma fonte real aprovada para demonstrar frequência e cobertura. A idade de 90 dias é uma decisão local, sem atribuí-la ao ASVS. A política de retenção das cópias e o processo de prova de identidade exigem responsáveis operacionais. O leitor físico por si só não resolve esses dois pontos.

**TLS.** O laboratório usou identidades temporárias e uma regra `hostssl` com método `cert`. O servidor precisa validar a identidade do cliente mesmo quando a aplicação exige `sslcertmode=require`, como explicam as [opções de conexão do PostgreSQL](https://www.postgresql.org/docs/current/libpq-connect.html). O teste de sondas usa a identidade transmitida pelo adaptador privado com o certificado de teste. O terminador de produção permanece fora desse ensaio.

## Resultado dos ensaios

| Verificação | Resultado observado |
| --- | --- |
| Suíte Python 3.14.3 | 480 testes aprovados, incluindo 29 novos. Quatro grupos disjuntos de 331, 50, 50 e 49 testes, com 92% de cobertura de linhas em `app`. |
| JavaScript e navegador | 2 testes Node aprovados. Em Chromium isolado, uma página sintética executou o script real com respostas simuladas. A aba descartou dados após revogação, saída em outra aba e vencimento sem rede. |
| PostgreSQL 18.3 | TLS 1.3 e validação de certificados. Backup e restauração de uma tabela de controle por TLS em bases descartáveis. Fluxo de cadastro, confirmação, conferência e anonimização com a conta web restrita, inclusive verificação das permissões por coluna. |
| Perda do banco | Durante parada real do cluster de teste, `/health` retornou 200 ao monitor, `/readyz` e uma leitura autenticada retornaram 503. Após reinício, a leitura voltou a 200. Um ensaio separado fechou a conexão durante a confirmação sem deixar presença nem comprovante. |
| Logs | Uma leitura autenticada pelo cliente WSGI produziu o mesmo ID na resposta, no evento autenticado e na linha JSON. O teste não encontrou o usuário, a senha nem o segredo TOTP sintéticos nessa linha. Ainda falta o coletor real. |
| Qualidade | Flake8, Pyright para Linux e Windows, compilação, `pip check` e `git diff --check` passaram. O `pip-audit` não relatou vulnerabilidades conhecidas nas resoluções de `requirements.txt` e `requirements.lock` durante a consulta. |
| Imagem | Configuração do Compose validada. O serviço Docker não estava disponível. Não houve compilação da imagem nem execução remota da rotina diária nesta revisão. |

Os ensaios de PostgreSQL com certificados, perda total do banco e navegador isolado foram executados à parte. Os comandos da suíte abaixo repetem a cobertura automatizada versionável. A cobertura mede linhas executadas, sem equivalência com o percentual de controles atendidos.

## Como repetir a validação

Com Python 3.14, dependências de desenvolvimento e `APP_TEST_DATABASE_URL` apontando para uma base PostgreSQL **descartável e exclusiva para testes**, na raiz do projeto, execute

```text
python -m pytest -q tests -k l12_
node --test tests/session-cleanup.test.mjs
python -m coverage run --source=app -m pytest -q tests
python -m coverage report
python -m flake8 . --max-complexity=10 --max-line-length=127
python -m pyright --pythonplatform Windows app
python -m pyright --pythonplatform Linux app
python -m pip_audit -r requirements.lock
python -m pip_audit -r requirements.txt
```

O ensaio de privilégios exige uma base dedicada com privilégio de preparação. Aplique [os grants](../scripts/grant_runtime.sql) na base de laboratório e abra uma nova conexão com o papel web. Confirme `SELECT` e `INSERT` na trilha, só `SELECT` em `audit_chain_state`, nenhum `DELETE` de presença e atualização apenas de `notes` e `exported_file`. Registre uma presença fictícia, confira o vínculo, remova o cadastro e verifique a cadeia. Não execute esse roteiro na base de operação.

As [instruções de implantação](../DEPLOY.md) detalham o novo formato de listas, a entrega de chaves, os certificados de monitoramento e a atualização das permissões. As referências de operação incluem as orientações do OWASP para [registros de segurança](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html) e [gestão de segredos](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html).
