# Presença Clínica · Avaliação de segurança e desempenho

**Primeira revisão local · 24 de dezembro de 2026**

> Documento histórico das medições, dos 19 itens da imagem e da situação
> inicial. Os números, achados e próximos passos abaixo descrevem a primeira
> rodada. A [segunda avaliação](aceite-seguranca.md) substitui as decisões
> de segurança desta página. A coluna `Situação inicial` no CSV permite
> recuperar a classificação anterior. Consulte também a [revisão L3](aceite-l3.md).

| Decisão | Condições |
| --- | --- |
| **Demonstração local com dados sintéticos** | Aceitável com as restrições abaixo. Executar em `127.0.0.1`, em máquina e banco isolados. Usar apenas o simulador e fotos artificiais. |
| **Gravação pública** | Iniciar a gravação depois da configuração do MFA. Manter fora do vídeo o QR, segredo, códigos de recuperação, credenciais, URLs privadas, terminal, caminhos pessoais e logs. Conferir os quadros e os comprovantes antes de divulgar. |
| **Biometria real, rede pública ou dados de pacientes** | **Não liberar.** Faltam homologação do sensor e do canal de captura, controles de dados e infraestrutura, validação independente e definição de responsabilidades. |
| **Distribuição do código** | Esta avaliação cobre a árvore local de Presença Clínica. Publicar apenas o repositório independente após revisão do conteúdo final, escolha da licença e conferência das dependências. |

O usuário da aplicação é o profissional que opera o sistema. O segundo fator
protege essa conta. A suposta digital do paciente é uma amostra de **texto**
comparada pelo `MockBiometricProvider`. A câmera serve para a foto. Nenhum
desses recursos demonstra que uma pessoa apresentou um dedo a um sensor.
A ficha identifica cada evento pelo número do registro. Isso não tem valor
de assinatura digital nem demonstra presença física por si só.

## Escopo e critério

O material recebido foi uma imagem com 19 itens. Não havia arquivo de vídeo
para examinar falas ou quadros adicionais. A revisão incluiu os serviços
Flask e PostgreSQL, a camada HTTP, telas, scripts, configurações, dependências
Python e o histórico Git alcançável do repositório independente. Usou inspeção
do código e testes funcionais defensivos com registros sintéticos. Não houve
acesso a uma instalação clínica, coleta de digitais, análise do equipamento,
avaliação externa da infraestrutura nem teste de intrusão.

O [OWASP Top 10 de 2025](https://owasp.org/Top10/2025/) organiza as categorias
de risco. Para critérios verificáveis, adotei como referência de trabalho o
[ASVS 5.0.0](https://asvs.owasp.org/downloads/) até L2 e mantive L3 no inventário
para decisão antes do uso com dados sensíveis. Para o [CIS Controls v8](https://www.cisecurity.org/controls/v8)
usei os 18 controles e o [IG2](https://www.cisecurity.org/controls/implementation-groups/ig2)
como ponto de partida para uma instalação com informação sensível. O responsável
pela instalação deve confirmar o grupo e a aplicabilidade de cada salvaguarda.
**Esta revisão não concede certificação, aprovação clínica ou conformidade integral.**

## Riscos que mudaram nesta revisão

A prioridade considera o impacto sobre acesso, registro de presença e exposição
de informação. A classificação é qualitativa, sem atribuição de pontuação CVSS.

| Prioridade | Situação anterior | Mudança aplicada e evidência de regressão |
| --- | --- | --- |
| Alta | Pacientes sem unidade apareciam para profissionais com unidade atribuída. | A unidade agora deve coincidir nas leituras verificadas. Testes de busca, contagem, lista, registros, comprovante e ficha em [test_unit_access.py](../tests/test_unit_access.py) e [test_web.py](../tests/test_web.py). Verificar atribuições antes de atualizar uma base. |
| Alta | O cadastro do segundo fator recebia segredo e recuperação como campos do navegador. O mesmo passo TOTP podia voltar a ser aceito. | Proposta assinada pelo servidor, vinculada à sessão e válida por cinco minutos. TOTP apenas no intervalo corrente de 30 segundos. PostgreSQL consome cada passo uma vez, inclusive no cadastro, e serializa o uso de códigos de recuperação. [Testes de autenticação](../tests/test_auth_audit.py) e [TOTP](../tests/test_two_factor.py). |
| Alta | Sessão com estágio desconhecido podia ser ativada. A confirmação de MFA e a reautenticação conservavam credenciais. O reset não encerrava todas as sessões. | Rejeição de estágio desconhecido, rotação de cookie e CSRF, verificação de validade no banco, revogação no reset. [Testes web](../tests/test_web.py) cobrem o descarte do cookie anterior. |
| Alta | Uma resposta afirmativa do leitor podia prevalecer mesmo com equipamento indisponível. Falhas internas podiam chegar à tela. | Serviços recusam modelo incompatível, resposta de outro provedor, sinal de indisponibilidade e pontuação não finita. Erros externos são genéricos. [Testes do conector](../tests/test_biometric_integration.py) conferem ausência de novo registro e comprovante. |
| Alta | A ficha exibia um valor estável calculado a partir do modelo e o descrevia como assinatura. Listas decifravam dados sem uso na tela. | A ficha usa o ID de cada evento. Seletor, lista web e API usam consultas que não retornam fotos ou modelos. [Testes de serviço](../tests/test_services.py). Revise arquivos antigos separadamente. |
| Alta | A inicialização admitia configurações inadequadas para produção. | [Servidor](../app/web.py) valida ambiente, HTTPS, base pública, cookies seguros, chave explícita com ao menos 32 caracteres, cifra, configuração de conector e bloqueio de setup e exceções. [Testes de configuração](../tests/test_config.py). O tamanho mínimo não mede a aleatoriedade da chave. |
| Média | Marcadores JPEG e Base64 podiam passar sem uma imagem completa. Um erro de formulário podia devolver a amostra no HTML. | Uma imagem JPEG, limite de 80.000 bytes antes e depois, até 1.024 × 1.024 pixels, decodificação estrita, nova codificação RGB sem metadados da origem. A amostra e a captura enviada são descartadas nos erros. [Orientação OWASP para arquivos](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html). |
| Média | O lock fixava Werkzeug 3.1.8. O CI continha senhas descartáveis literais. | Atualização para 3.1.9 pelo [aviso de segurança para Windows](https://github.com/advisories/GHSA-g6x2-hccm-hh4m). O [CI](../.github/workflows/python-app.yml) gera credenciais efêmeras e publica o banco de teste só em loopback. A exposição prática do aviso no sistema não foi demonstrada. |

A inicialização do esquema acrescenta `user_mfa.last_totp_step` com valor inicial
`-1`. Em bases preexistentes, o primeiro uso após a atualização inicia o controle
de consumo. Se houver instalação anterior, planejar backup e restauração de teste,
revogar as sessões anteriores na transição e verificar o relógio. Quando o cookie
seguro é obrigatório, o nome passa a ter o prefixo `__Host-`. Depois de uma
reautenticação, formulários abertos em outras abas podem precisar de recarga.
As [regras de sessão da OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)
orientam a renovação da credencial na mudança de privilégio.

## Os 19 pontos da imagem

**Local** indica que o comportamento foi observado ou testado no escopo
descrito. **Parcial** indica que resta uma condição de uso ou evidência.
**Fora do escopo atual** indica tecnologia ausente. Nenhum resultado se estende
automaticamente à próxima versão, ao proxy, ao SDK ou à máquina de outra pessoa.

| Nº | Item | Resultado | Evidência e ação necessária |
| --- | --- | --- | --- |
| 1 | Chaves de API | Parcial | A API interna usa sessão e permissão `api:read` do administrador. Não foi identificada chave externa necessária à demonstração. Segredos do futuro SDK devem vir de fonte controlada. |
| 2 | Proteção do .env | Local | [.gitignore](../.gitignore) e [.dockerignore](../.dockerignore) excluem configurações privadas. `.env.example` é o modelo. O diretório servido contém os recursos web. Conferir ACLs e o contexto real do build. |
| 3 | Senhas no código | Local | Credenciais operacionais vêm do ambiente ou do cadastro inicial. O CI gera senha por execução. Existem exemplos documentais e valores fictícios em testes. Não os reutilizar. |
| 4 | Login | Local | Senha com PBKDF2-SHA256, 600.000 iterações para novas senhas, salt, sessão no banco e MFA obrigatório no fluxo web. Não há acesso operacional no estágio pendente. A política de troca ainda precisa evoluir. |
| 5 | Permissão no servidor | Local | [Matriz de papéis](../app/services/auth_common.py), guardas das rotas e reautenticação para operações sensíveis. Os testes verificam recepção sem administração e auditoria sem edição. |
| 6 | IDs recebidos | Parcial | Validação de IDs, unidade no servidor e vínculo entre reautenticação e alvo nas operações aplicáveis. Validar alterações concorrentes de unidade entre leitura, autorização e gravação. |
| 7 | Cada um vê o seu | Parcial | O limite é a unidade. Colegas da mesma unidade compartilham pacientes. Contas sem unidade compartilham registros sem unidade. Admin tem visão global. A trilha de auditoria tem consulta global para quem tem permissão e reautenticação. Definir segregação antes de dados reais. |
| 8 | Banco restrito | Parcial | PostgreSQL sem porta publicada no Compose padrão e campos sensíveis cifrados. O exemplo compartilha o usuário de inicialização do banco com a aplicação, que cria tabelas. Separar funções e testar permissões mínimas. |
| 9 | Firebase, Supabase e armazenamento | Fora do escopo atual para os dois serviços | Persistência em PostgreSQL e comprovantes locais `.brec`. [Testes de criptografia](../tests/test_encryption.py) e de caminhos. Downloads, cópias e impressões dependem de controle próprio. |
| 10 | Administração protegida | Local | Primeiro cadastro condicionado, MFA, permissões, motivo e reautenticação. Reset encerra sessões. Exigir identidade confirmada fora do sistema para recuperação e revisar o acesso administrativo. |
| 11 | Depuração | Local | Flask com DEBUG desativado e Waitress com `expose_tracebacks=False`. Não usar servidor de desenvolvimento para exposição externa. |
| 12 | Erros sem detalhes internos | Parcial | Páginas de erro e falhas do leitor sem detalhes técnicos. O log de acesso grava a rota reconhecida, sem caminho livre ou consulta. Ainda há endereço de origem no log opcional. Revisar retenção e registros de terceiros. |
| 13 | Validação no servidor | Parcial | Formulários URL-encoded limitados por padrão a 220.000 bytes, um valor por chave, HTTP 400/413. Validações de campos e regras nos serviços. Falta inventário de limites de cada parâmetro de consulta e de cada integração. |
| 14 | Tratamento das entradas | Parcial | Escape Jinja, validação por tipo, destino de redirecionamento controlado e descarte de campos sensíveis em falhas. Falta revisão completa dos contextos de saída. Buscas com `q` na URL continuam possíveis. |
| 15 | Upload | Local | O único arquivo tratado aqui é a foto JPEG em data URL. Sem nome ou caminho escolhido pelo usuário. [Testes](../tests/test_services.py) de estrutura, tamanho, conteúdo adicional e remoção de metadados. |
| 16 | Injeção SQL | Parcial | Valores parametrizados via psycopg nas consultas avaliadas. Listas usam `ANY(%s)` e cláusulas opcionais são internas. Falta revisão independente das consultas dinâmicas e rotinas operacionais. |
| 17 | Limite de tentativas | Parcial | Bloqueios persistidos para login, MFA e reautenticação. Limite HTTP em memória por processo. Projetar limite por paciente e sensor, alertas, relógio sincronizado e coordenação entre instâncias. |
| 18 | Segredos no Git | Local | Uma revisão inicial alcançável, sem remoto. Verificação local por nomes e padrões de tokens, chaves privadas e URLs. Nenhuma credencial real identificada. Há credenciais fictícias no CI histórico e exemplos. Repetir verificação especializada imediatamente antes de publicar. O repositório de origem não integra o escopo. |
| 19 | Cabeçalhos e CORS | Parcial | CSP restritiva, prevenção de enquadramento, `nosniff`, `no-store`, `no-referrer` e CORS sem autorização externa na aplicação. HSTS sobre HTTPS. [Testes HTTP](../tests/test_web_security.py) e teste de origem externa em `test_web.py`. Falta testar o proxy implantado. |

## Aceite OWASP

A [matriz ASVS em CSV](matriz-asvs-5.csv) registra os 345 identificadores da
[edição oficial 5.0.0](https://github.com/OWASP/ASVS/blob/v5.0.0/5.0/docs_en/OWASP_Application_Security_Verification_Standard_5.0.0_en.csv).
Cada linha traz nível mínimo, capítulo, situação, evidência e próximo passo.
Consultar a redação integral na edição indicada. “Evidência local” significa
que existe evidência no cenário delimitado. “Parcial” aponta uma parte
confirmada com outra em aberto. “Pendente” indica uma lacuna conhecida.
“Não avaliado” inclui itens que podem não se aplicar. Nenhum deles recebeu
aprovação presumida.

| Escopo | Evidência local | Parcial | Pendente | Não avaliado | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| L1 e L2 cumulativos | 26 | 29 | 11 | 187 | 253 |
| L3 adicional | 0 | 0 | 0 | 92 | 92 |

Exemplos com evidência são V6.5.1 e V6.5.5 para consumo único e validade
do código, V7.2.4 para rotação de sessão e V5.2.2 para conferência da foto.
Os itens de autorização V8.2.1–3 permanecem parciais. Entre as lacunas estão
a troca de senha pelo próprio titular e a verificação de senhas comuns ou
comprometidas, V6.2.2–4 e V6.2.12. Para dados clínicos e biométricos, incluir
os requisitos aplicáveis de L3 e autenticação administrativa resistente a
phishing na decisão sobre o nível final.

### As dez categorias de 2025

| Categoria | Evidência no projeto | O que ainda impede o aceite integral |
| --- | --- | --- |
| A01 · Controle de acesso | Permissões, unidade, CSRF, bloqueio de sessão pendente e vínculo ao alvo | Política de contas sem unidade, auditoria global e consistência na transferência de paciente |
| A02 · Configuração | Validação no servidor oficial, erros genéricos, limite de formulário e cookies seguros em produção | Verificar proxy, terminal, rede, usuário do banco e qualquer outro ponto de inicialização WSGI |
| A03 · Cadeia de fornecimento | Lock, [inventário](componentes-de-terceiros.md), pip-audit e CI revisado | Conferir hashes de artefatos, versões imutáveis de imagens e ações, binários nativos e procedência do SDK |
| A04 · Criptografia | Proteção de campos via DPAPI ou biblioteca de criptografia, senhas com salt e comprovantes protegidos | Separação e rotação de chaves, recuperação e TLS até o banco. A mesma chave raiz sustenta múltiplas funções |
| A05 · Injeção | SQL parametrizado, escape de HTML e teste de redirecionamento | Revisar comandos operacionais, contextos de saída e futuras entradas do equipamento |
| A06 · Projeto inseguro | Papéis separados, consultas reduzidas e identificador do evento desvinculado do modelo | Origem física, vínculo entre captura e atendimento, privacidade e alternativa auditável |
| A07 · Autenticação | MFA, consumo único, troca de token e bloqueio de tentativas | Política de senhas, recuperação com identidade verificada e proteção administrativa resistente a phishing |
| A08 · Integridade de software e dados | Proposta de matrícula assinada e trilha encadeada | Proveniência de pacotes, sensor e atualizações. Custódia independente da trilha |
| A09 · Registro e alertas | Eventos, identificador de requisição e metadados reduzidos | Alertas com responsáveis, testes de detecção, retenção protegida e monitoramento externo |
| A10 · Condições excepcionais | Recusa controlada do leitor, prontidão e validação do ambiente | Exercitar interrupções de banco, gravação, energia e auditoria. Conciliar comprovantes e registros após falhas |

## CIS Controls v8

O [catálogo do CIS](https://www.cisecurity.org/controls/cis-controls-list)
e a [especificação de avaliação da versão 8](https://cas8.docs.cisecurity.org/en/latest/)
abrangem software, pessoas, dispositivos, redes e processos. A tabela cobre
os 18 controles em nível de triagem. **A avaliação de cada salvaguarda do
grupo de implementação continua pendente.**

| Controle | Evidência disponível | Evidência a obter e responsável sugerido |
| --- | --- | --- |
| 1 · Ativos | Componentes necessários descritos | Infraestrutura deve inventariar estações, servidores, sensores, responsáveis e descarte |
| 2 · Software | Dependências Python fixadas | Engenharia deve incluir SO, imagens, bibliotecas nativas, navegador, driver, firmware e SDK no inventário |
| [3 · Dados](https://cas8.docs.cisecurity.org/en/latest/source/Controls3/) | Inventário parcial e escopo de acesso, salvaguardas 3.2 e 3.3 | Privacidade e infraestrutura devem definir finalidade, retenção, acesso, expurgo e rastreio de cópias |
| 4 · Configuração segura | Validações de inicialização, limites e cabeçalhos | Infraestrutura deve conferir SO, proxy, banco, firewall e dispositivos |
| 5 · Contas | Contas nominativas, papéis e desativação | Gestão deve revisar admissões, saídas, inatividade e contas técnicas periodicamente |
| [6 · Acesso](https://cas8.docs.cisecurity.org/en/latest/source/Controls6/) | Revogação e MFA administrativo, apoio a 6.2 e 6.5 | Segurança deve demonstrar aprovação, revisão e remoção de privilégios, inclusive em banco e host |
| 7 · Vulnerabilidades | Auditoria dos pacotes e correção do lock | Engenharia deve definir prazo por severidade, canal de reporte privado, rotina de atualização e reteste |
| [8 · Logs](https://cas8.docs.cisecurity.org/en/latest/source/Controls8/) | Trilha de eventos e metadados, apoio a 8.2 e 8.5 | Operação deve validar sincronismo, espaço, coleta externa, revisão, proteção e retenção |
| 9 · Navegadores e e-mail | Políticas HTTP para navegador | TI deve controlar versões, extensões, câmera e canais externos de envio. O fluxo não envia e-mail |
| 10 · Proteção contra malware | Limite e normalização de JPEG | TI deve comprovar proteção das estações, controle de mídia e integridade de instaladores |
| [11 · Recuperação](https://cas8.docs.cisecurity.org/en/latest/source/Controls11/) | [Scripts e instruções](../scripts/BACKUP-RESTORE.md) | Operação deve restaurar banco, comprovantes e chaves em ambiente isolado e registrar tempos e integridade conforme 11.5 |
| 12 · Infraestrutura de rede | Publicação local por padrão no Compose | Infraestrutura deve validar segmentação, restrição de administração e caminho TLS |
| 13 · Defesa da rede | Sem monitoramento de rede demonstrado | Segurança deve comprovar filtragem e resposta a eventos de rede |
| 14 · Capacitação | Manual de operação | Gestão deve treinar recepção, administradores e suporte em sigilo, contingência e recuperação |
| 15 · Prestadores | Contrato técnico de provedor | Compras e privacidade devem avaliar fabricante, suporte remoto, dados enviados, contratos e fim de suporte |
| [16 · Software seguro](https://cas8.docs.cisecurity.org/en/latest/source/Controls16/) | Contrato, regressões, inventário e auditoria, apoio a 16.1, 16.4 e 16.5 | Engenharia deve manter processo de reporte, revisão, rastreio de versões e análise de risco da captura |
| 17 · Incidentes | Auditoria permite iniciar investigação | Responsável pela instalação deve testar resposta, preservação de evidência, comunicações e revogação |
| 18 · Validação independente | Fora do escopo desta revisão | Segurança deve providenciar avaliação autorizada, registrar correções e exigir reteste antes de produção |

## Condições para usar um leitor físico

1. **Impedir que texto livre represente uma captura real.** O conector precisa
   comprovar origem, integridade e atualidade da leitura. Vincular a operação
   a paciente, unidade, terminal e finalidade, com confirmação única e curta
   pelo servidor. Evidenciar rejeição de confirmação repetida, vencida ou de
   outro atendimento. A configuração de nome do provedor sozinha é insuficiente.
2. **Homologar o conjunto real.** Registrar modelo, firmware, driver, versão e
   origem do SDK. Exigir evidência de proteção contra apresentação de artefatos,
   taxas de falsas aceitações e recusas, limiar documentado e tratamento
   de sensor indisponível. O [NIST SP 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b.html#biometrics)
   orienta a avaliação técnica de biometria na autenticação. Aplicá-lo aqui
   como referência de risco, considerando que presença e login têm finalidades distintas.
3. **Minimizar e documentar os dados.** Não persistir a imagem bruta da digital.
   Verificar buffers, temporários, diagnósticos, exportações e serviços do
   fabricante. Documentar bases de tratamento, acesso, retenção, descarte e
   resposta a incidentes. A [LGPD, arts. 5º, II e 11](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm)
   trata dados de saúde e biométricos vinculados à pessoa como sensíveis.
   O responsável pelo tratamento deve justificar a hipótese legal aplicável
   e avaliar a necessidade de relatório de impacto com a equipe de privacidade.
4. **Proteger a operação.** Exigir unidade definida para operação real ou
   documentar uma alternativa restritiva. Delimitar auditoria e acessos por
   função. Prever atendimento alternativo com autorização e trilha própria
   quando a leitura falhar ou for inviável. Não rotular essa alternativa
   como validação biométrica.
5. **Separar banco, aplicação e administração.** O exemplo de Compose usa
   `POSTGRES_USER` para inicialização e sugere a mesma identidade no DSN.
   A [imagem oficial do PostgreSQL](https://hub.docker.com/_/postgres)
   cria esse usuário com privilégios elevados. Separar inicialização, migração
   e uso diário, retirar segredos administrativos do ambiente da aplicação e
   conferir os privilégios efetivos. Validar TLS, cofre, rotação e restauração.
   Manter o setup web desativado em produção.
6. **Reavaliar após integração.** Fechar cada item aplicável do ASVS e do CIS
   com teste, evidência, responsável e data. Registrar justificativas para os
   casos não aplicáveis. A implantação continua bloqueada sem esse aceite.

## Desempenho, privacidade e complexidade

Comparei a revisão inicial com o resultado local em Windows, Python 3.14.3,
PostgreSQL 18.3 temporário em loopback, cifra de software e 60 pacientes
sintéticos. Cada paciente recebeu um procedimento, foto JPEG de 240 × 320
e amostra simulada. Depois do aquecimento, medi 15 execuções sequenciais de
cada operação com relógio monotônico, sem a suíte em paralelo. A contagem de
entradas no repositório e de chamadas de `_decrypt_field` foi feita à parte.
Em cada entrada medida houve um SELECT. O pool reaproveita conexões.

| Operação | Consultas | Chamadas de decifragem | Fotos e modelos decifrados | Mediana | Máximo |
| --- | ---: | ---: | --- | ---: | ---: |
| Seletor anterior, 60 pacientes | 62 | 1.260 | 60 e 60 | 68,88 ms | 71,54 ms |
| Seletor atual, 60 pacientes | 1 | 180 | 0 e 0 | 4,09 ms | 5,75 ms |
| Página anterior, 10 de 60 | 12 | 270 | 10 e 10 | 14,58 ms | 15,94 ms |
| Página web atual, 10 de 60 | 3 | 110 | 0 e 0 | 6,42 ms | 8,97 ms |

A mediana caiu cerca de 94% no seletor e 56% na página. O teste mede o
serviço, sem tempo de rede externa, navegador, gravação ou leitor. O conteúdo
necessário para cada tela permaneceu o mesmo. O seletor usa
`list_patients_with_biometrics` e a página web e API usam
`page_patient_summaries(limit=10)` neste ensaio. A página interna completa,
`page_patients`, continua disponível para rotinas que usam o cadastro completo.
A versão anterior usava essa página para montar a listagem web.

**Limite de escala.** A ordenação alfabética ainda decifra os nomes do conjunto
visível antes da paginação. O seletor deste ensaio listava todos os elegíveis. Ele foi substituído pela [seleção individual](fluxo-recepcao.md).
O custo cresce com a unidade. Antes de aumentar a base, medir a busca por
prefixo, a latência p95 com vários operadores, a memória e o tempo de
verificação da cadeia da auditoria. Evitar cache de identificadores decifrados.

**Complexidade.** O Radon encontrou 14 funções ou métodos acima de 10 de
complexidade ciclomática, tanto antes como depois, em 544 e 553 blocos
respectivamente. O Flake8 usa outra contagem. Três pontos que merecem atenção
são `_row_to_patient` (27), o construtor de `DataProtector` (23) e
`update_patient` (20). O índice de manutenibilidade do Radon para
`operations.py` foi de 6,65 para 6,60 e para `patient_repository.py` foi
de 21,72 para 18,17. A projeção explícita reduz a exposição de dados ao custo
de manter dois formatos de leitura. Os testes precisam acompanhar ambos.

Removi montadores de resposta duplicados no MFA e reutilizei os existentes.
A seleção de IDs e a busca em lote dos procedimentos são compartilhadas.
A próxima simplificação útil é reduzir a repetição de guardas e respostas
nos demais blueprints com testes de contrato, sem reescrever o sistema.
O processamento de JPEG adicionou `simplejpeg` e sua dependência NumPy,
com custo de distribuição e atualização de código nativo. A escolha restringe
a decodificação ao formato necessário e evita implementar um leitor de imagem
próprio. A versão testada do Pillow foi descartada devido a um
[aviso pendente em outro recurso da biblioteca](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9).
A aplicação não usa esse recurso e nenhum alerta foi suprimido.

Os [tempos brutos das 60 medições](medicoes-listagens.csv) estão em milissegundos.
As contagens das colunas de acesso e campos são as observadas na execução
instrumentada de cada cenário, repetidas para facilitar comparações.

**Concorrência durante migrações.** Na primeira execução da suíte em
quatro processos, duas migrações de registros antigos entraram em impasse
com a criação de tabelas em outros esquemas temporários. A rotina executava
`ANALYZE` sobre todo o banco. Agora limita a atualização de estatísticas
a `patients` e `attendance_records` no esquema da aplicação. A
[documentação do PostgreSQL](https://www.postgresql.org/docs/18/sql-analyze.html)
descreve esse escopo. A mudança não substitui o plano de migração nem
garante ausência de contenção em todas as cargas.

## Como conferir os resultados

Referência anterior local `0dd4368`. As correções estão na árvore de trabalho
da cópia independente. O [contrato de segurança](contrato-seguranca.md)
descreve entradas, saídas, limites e transições. As [instruções de testes](qualidade-e-testes.md)
explicam como configurar um banco descartável com `APP_TEST_DATABASE_URL`.
Usar um ambiente Python isolado e um banco novo sem dados clínicos.
Não apontar os testes para uma instalação em uso.

```powershell
python -m pip install -r requirements.lock -r requirements-dev.txt
python -m pip check
python -m pip_audit -r requirements.lock
python -m pip_audit -r requirements.txt
python -m flake8 . --count --max-complexity=10 --max-line-length=127 --statistics
python -m pyright --pythonplatform Linux app
python -m pyright --pythonplatform Windows app
python -m compileall -q app tests scripts
python -m coverage run --source=app -m pytest -q tests
python -m coverage report
python -m radon cc app -s
python -m radon mi app -s
```

| Validação | Resultado observado |
| --- | --- |
| Dependências | `pip check` sem conflitos. `pip-audit` sem avisos conhecidos e sem itens pulados nos 21 pacotes fixados, nas 21 resoluções das faixas e nos 64 pacotes de execução e teste do ambiente avaliado. As listas se sobrepõem. Resultado limitado à base de avisos consultada na data. |
| Código | Flake8 sem ocorrências com a configuração do projeto. Pyright com zero erros e avisos nos dois alvos. Compilação e `git diff --check` passaram. A análise estática para Linux ocorreu no Windows. |
| Automação | YAML do workflow lido com parser seguro e configuração de Compose validada. Serviço Docker indisponível. Sem execução da imagem, do pipeline remoto ou de um servidor Linux nesta revisão. |
| Material para publicação | Conferidos os links locais do relatório, o inventário de pacotes e as exclusões de arquivos de execução. A busca de padrões no Git não comprova ausência de todos os segredos possíveis. Repetir no conjunto exato que será publicado. |
| Suíte final | 367 testes aprovados com PostgreSQL descartável, distribuídos em quatro processos independentes de 259, 36, 36 e 36 casos. Cobertura combinada de 92% das instruções de `app`, com 390 de 4.753 sem execução. As duas migrações que antes entraram em impasse passaram na nova rodada paralela. |

Cobertura de código não mede conformidade. O resultado vale para o simulador
e os casos executados. Não foi criada uma base de demonstração permanente.
