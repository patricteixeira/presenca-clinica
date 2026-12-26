# Presença Clínica · Aceite de segurança da demonstração

**24 de dezembro de 2026 · Segunda revisão local**

> A [terceira revisão](aceite-l3.md) avalia os 92 requisitos exclusivos
> de L3 e as condições adicionais nos níveis anteriores. Esta página preserva
> o recorte histórico de L1, L2 e CIS v8. A [revisão dos 24 itens
> parciais](revisao-controles-l1-l2.md) detalha as mudanças posteriores.
> A [revisão das 48 salvaguardas CIS](revisao-cis-v8.md) registra o
> ensaio de recuperação e a evidência de cada item. A tabela incorpora
> essas revisões. Os testes descritos nesta página são os da segunda revisão.

**Decisão** — Usar apenas em máquina isolada, banco de demonstração e
`127.0.0.1`, com pessoas, documentos e amostras fictícios. **Não liberar
para uso clínico, coleta física ou exposição à internet.** A aplicação de
demonstração compara texto. O MFA autentica o profissional. Nenhum dos dois
comprova que um paciente colocou o dedo em um sensor.

O código de produção recusa o envio de uma amostra digitada. Configurar uma
classe de provedor, sozinho, não habilita a captura física. O fluxo deverá
receber uma confirmação autenticada e de uso único do leitor homologado.
A câmera de foto não participa da autenticação.

## Resultado e rastreabilidade

- [Matriz ASVS 5.0.0](matriz-asvs-5.csv) com os IDs da
  [edição oficial](https://asvs.owasp.org/downloads/). Para reproduzir o lote
  solicitado, filtre `Nível mínimo` por L1 e L2 e `Situação inicial` por
  `Não avaliado`. Foram reexaminados também os 66 itens já classificados.
- [Matriz CIS v8](matriz-cis-v8.csv) com as 153 salvaguardas nos 18 controles
  do [CIS Controls v8](https://www.cisecurity.org/controls/v8), usando a
  [especificação de avaliação da versão 8](https://cas8.docs.cisecurity.org/en/latest/).
  O inventário cobre todos os grupos. A coluna de assunto é uma síntese
  em português. Importe a coluna de ID como **texto** para distinguir 3.1 de 3.10.
- [Primeira avaliação](avaliacao-seguranca.md) preserva os 19 itens da imagem,
  os riscos anteriores e a medição de desempenho. A classificação vigente é
  a das matrizes acima. [Contrato das operações](contrato-seguranca.md) e
  [política de segurança](../SECURITY.md) completam as evidências.

| Recorte | Evidência local | Parcial | Externo | Governança | Não aplicável | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Somente os 187 restantes do ASVS | 97 | 7 | 12 | 0 | 71 | 187 |
| ASVS L1 e L2, incluindo os 187 | 151 | 15 | 15 | 0 | 72 | 253 |
| CIS v8 | 33 | 30 | 59 | 31 | 0 | 153 |

**Evidência local** indica suporte verificável nesta versão, por teste,
inspeção ou documento conforme o requisito. **Parcial** separa o mecanismo
implementado do que falta provar. **Externo** exige ambiente, equipamento
ou validação independente. **Governança** envolve decisões e execução pela
organização. **Não aplicável** inclui, por exemplo, funções exclusivas de
OAuth, GraphQL e WebRTC que a aplicação não oferece. Reavaliar se forem
introduzidas. Os 92 itens exclusivos de L3 têm [parecer separado](aceite-l3.md).
Não somar os dois recortes ASVS desta página nem interpretar
o número de testes como porcentagem de conformidade.

A revisão local cobre o código independente e o banco sintético. Não inclui
inspeção do projeto anterior, de redes clínicas ou de equipamentos reais.
Não houve teste de intrusão ou certificação. O uso de dados clínicos e
biométricos demanda uma decisão explícita sobre os requisitos adicionais
de L3 e validação independente antes do atendimento.

## Riscos, causas e verificações

O [OWASP Top 10 de 2025](https://owasp.org/Top10/2025/) orienta a leitura
dos riscos. O ASVS dá os identificadores de verificação. A tabela também
atualiza os 19 pontos da imagem pelo número original.

| Categoria e pontos | Causa e mudança aplicada | Onde verificar |
| --- | --- | --- |
| A01 · 5, 6, 7 e 10 | A unidade poderia mudar entre consulta e escrita. O serviço reconfere o escopo sob bloqueio. Produção exige unidade ativa para recepção e auditoria. A trilha global exige administrador. | [Escopo](../tests/test_unit_access.py), [serviços](../tests/test_services.py) e [fluxos web](../tests/test_web.py) |
| A02 · 1, 2, 8, 9, 11 e 19 | O processo web recebia configuração administrativa. Preparador separado, privilégios reduzidos, cookies seguros, isolamento de origem e validação de inicialização. Sem Firebase ou Supabase. | [Configuração](../tests/test_config.py), [segurança HTTP](../tests/test_web_security.py), [permissões](../scripts/grant_runtime.sql) |
| A03 · 18 | Versões sozinhas não identificavam o artefato. Fixação de hashes para os pacotes de execução, cópia explícita na imagem e agenda de atualização. A imagem, o executor e as ações de CI ainda precisam de validação de procedência na entrega. | [Lock](../requirements-hashes.lock), [inventário](componentes-de-terceiros.md), [CI](../.github/workflows/python-app.yml) |
| A04 · 1, 3 e 8 | A chave local era gravada com permissões herdadas. Criação exclusiva, modo 0600 em POSIX e recusa de chave vazia. Envelope antigo de software recusado em produção. | [Cifra](../tests/test_encryption.py) e [configuração](../tests/test_config.py) |
| A05 · 13, 14 e 16 | Limites de parâmetros, IDs positivos, rejeição de chaves duplicadas, busca por POST com CSRF, escape do HTML e consultas parametrizadas. | [Testes web](../tests/test_web.py), incluindo histórico, URLs, filtros e campos fora do contrato |
| A06 · 6, 7 e 15 | Uma string de demonstração não prova origem física. O servidor de produção rejeita essa entrada. A foto requer JPEG limitado, decodificado e regravado. | [Integração](../tests/test_biometric_integration.py), [serviços](../tests/test_services.py), `test_acceptance_no_manual_biometrics_in_production` |
| A07 · 3, 4, 10 e 17 | Contadores por fluxo, titular e origem. Login em duas etapas, recuperação individual de uso único, renovação de sessão, troca própria de senha, reautenticação administrativa com MFA e revogação. | [Contas](../tests/test_auth_audit.py) e [segundo fator](../tests/test_two_factor.py) |
| A08 · 8 e 18 | A conta de execução não pode criar o esquema, editar ou apagar a trilha. Arranque restrito exige impressão da chave e trilha íntegra. Cargas fictícias recusam produção e perfil desconhecido. | [Preparação](../scripts/prepare_database.py), [carga fictícia](../tests/test_seed_scripts.py), ensaio de restauração |
| A09 · 12 e 17 | A origem aparecia em claro e a leitura clínica tinha pouca rastreabilidade. Agora há origem pseudonimizada, metadados permitidos, classe de falha e eventos de leitura clínica. | [Logs](../tests/test_logging.py), `test_acceptance_clinical_read_audited` e `test_acceptance_access_source` |
| A10 · 12, 13 e 15 | Mensagens inesperadas e diagnóstico interno do driver não são enviados ao navegador. Conferência malformada ou indisponível não confirma a presença. | `test_acceptance_unexpected_error_private`, `test_acceptance_status_no_provider_detail` e testes do conector |

## Modelo de ameaças e permissões

```text
Navegador do profissional → origem HTTPS exclusiva → proxy controlado
    → Waitress no mesmo host → Flask e serviços → PostgreSQL com verify-full
                                      ├→ volume privado de comprovantes
                                      ├→ stdout protegido → coletor separado
                                      └→ conector local → leitor ainda não homologado
Preparador isolado → mesmo banco e volume, apenas durante instalação ou migração
Cofre → segredos por processo, com custódia separada das cópias de dados
```

Este é o desenho de implantação pretendido. No ensaio, as conexões locais
ficaram em loopback e não houve cofre ou terminador TLS. A aplicação não
precisa de chamadas externas arbitrárias para servir páginas. Permitir só
os destinos aprovados para banco, tempo, monitoração, cofre e futuro agente.
O catálogo de pacotes pertence ao processo de construção. Não liberar a
estação, o navegador ou o leitor para definir identidade, autoridade ou
estado da transação. Tratar inclusive IDs internos como dados correlacionáveis.

| Operação e campos | Recepção | Auditoria | Administrador |
| --- | --- | --- | --- |
| Lista, ficha, histórico e registros | Própria unidade | Própria unidade | Global |
| Criar ou editar cadastro, contato, tratamento e foto | Própria unidade, sem definir outra | Sem escrita | Pode atribuir unidade ativa |
| Confirmar presença simulada na demonstração | Própria unidade | Sem escrita | Global |
| Comprovante com identificadores e observações | Unidade e confirmação | Unidade e confirmação | Confirmação |
| Trilha de eventos | Sem leitura | Eventos do próprio operador | Global |
| Usuários, papel, estado, unidade, reset e revogação | Sem acesso | Sem acesso | Confirmação de senha, fator e motivo |
| API de listagem | Sem acesso | Sem acesso | Campos definidos em `web_support` |
| Minha conta | Própria sessão | Própria sessão | Própria sessão |

Dados de senha, sementes, fotos e modelos não integram a API de listagem.
Documentos e prontuários vêm mascarados na API. Nome, nascimento, registros,
procedimentos e indicadores de cadastro continuam sensíveis. A edição e
documentos clínicos autorizados podem mostrar mais dados. A existência
de unidade não cria isolamento entre organizações distintas. No laboratório,
um profissional sem unidade só alcança o conjunto sem unidade.

A sessão vem do cookie opaco conferido no banco. Um novo login substitui a
sessão anterior. A janela de 15 minutos ociosa e o teto de 4 horas reduzem a
exposição em posto compartilhado. A confirmação adicional dura até 10 minutos,
por finalidade e com alvo quando exigido. O servidor é a referência de
validade. O script da aba reduz a permanência visual e não substitui bloqueio
do computador. Ao trocar a senha todas as sessões da conta são encerradas.

Por padrão, em 15 minutos, cinco falhas por identidade ou dez por origem
bloqueiam o fluxo por 15 minutos. Senha, MFA, reautenticação e conferência
do paciente têm contadores no PostgreSQL. A camada HTTP também limita por
minuto origem e sessão a 120 e 180 requisições e escritas a 30 e 60.
A camada HTTP vale por processo. Para escalar, exigir limite compartilhado.

A lista contextual de senhas considera o identificador da conta e as formas
normalizadas de “Presença Clínica”, “clínica médica”, “biometria”,
“administrador”, “password”, “senha” e “recepção”. Essa normalização só
orienta o bloqueio. O verificador preserva o texto literal. A lista externa
é consultada localmente conforme [DEPLOY](../DEPLOY.md). O teste usa resumos
sintéticos e não comprova a qualidade do corpus de uma futura instalação.

O bloqueio após [45 dias de inatividade](https://cas8.docs.cisecurity.org/en/latest/source/Controls5/)
usa a última autenticação completa ou a referência inicial. Uma migração
sem histórico concede uma janela inicial. A conta pode continuar aparecendo
como ativa no cadastro, mas o login é impedido. Um segundo administrador
deve conferir a identidade e o vínculo antes de desativar e reativar.
Se todos os administradores ficarem inativos, acionar a custódia do banco
e o procedimento formal de contingência. Não reabrir o setup público.

## Dados, chaves e registros

A política abaixo é uma especificação para validação. Antes de produção
a organização precisa aprovar e demonstrar sua execução.

| Classe | Conteúdo e acesso | Proteção e ciclo de vida |
| --- | --- | --- |
| Segredos | Chave da aplicação, senha do banco, TOTP, códigos e tokens de sessão. Acesso mínimo do processo e custódia autorizada. | Cofre e transporte protegido. Senha de usuário por PBKDF2 com sal, TOTP cifrado, recuperação com sal individual, cookie opaco e resumo no banco. Nunca incluir em logs. Revogar no desligamento ou suspeita de exposição. |
| Saúde e identificação | Cadastro, foto, modelo, tratamento, presença, fichas e recibos. Acesso por função e unidade. | Cifrar campos protegidos, comprovantes, discos e cópias. Validar integridade antes da recuperação. Não guardar imagem bruta da digital. Definir finalidade, prazo e descarte por classe antes de coletar. |
| Operacional restrito | IDs, unidade, horários, pontuação, indicadores, índices de busca e trilhas. Operação autorizada e segurança. | Metadados e índices permitem correlação mesmo com campos cifrados. Proteger armazenamento, consultas, exportação, impressão e cópias. Trilha com HMAC e armazenamento independente requerido. |
| Público | Recursos estáticos, documentação de distribuição e exemplos sintéticos. | Revisão de conteúdo, origem e integridade antes de publicar. Nunca misturar com material de atendimento. |

A retirada lógica não comprova destruição de cópias ou anonimização
irreversível. Rastrear exportações, mídias, backups e impressões. Sem política
aprovada de retenção clínica, impedir o ingresso de dados reais. Na
demonstração, eliminar os dados sintéticos, cópias e chaves temporárias ao
final do ensaio. Consultar [dados e privacidade](dados-e-privacidade.md).

### Inventário criptográfico e ciclo de chaves

| Material | Uso e implementação | Custódia e renovação |
| --- | --- | --- |
| `APP_SECRET_KEY` | Raiz compartilhada por sessão, HMAC da trilha, índices, assinatura da proposta e envelope de software contextualizado. | Gerar 32 bytes aleatórios por ambiente, injetar do cofre e separar o backup das cópias do banco. A raiz comum amplia o impacto de um incidente. |
| `APP_BACKUP_KEY` | Chave própria para o dump cifrado e autenticação do manifesto no fluxo `recovery_set` da revisão CIS. | Separar do segredo do serviço web. Reter cada versão pelo ciclo das cópias que dependem dela. |
| Envelope | AES-256-GCM com nonce aleatório e contexto autenticado, ou DPAPI conforme a plataforma. | DPAPI depende da identidade e da máquina. Documentar escopo, contexto, identidade de serviço e recuperação. Não confiar em portabilidade sem ensaio. |
| Autenticação | PBKDF2-SHA256 com 600 mil iterações para senhas novas. PyOTP para o autenticador. Recuperação com 24 símbolos, sal por código e PBKDF2. | Senhas antigas precisam de revisão antes de importar. Recusar recuperação legada sem sal. Substituir os códigos curtos antigos por recadastro acompanhado. |
| Banco e TLS | Papéis separados, certificados de servidor e credenciais externas ao código. | Definir emissor, vencimento, rotação e revogação. Testar confiança e falha fechada no destino. |

Para cada chave registrar proprietário, finalidade, ambiente, identificador
de versão, data, revisão, acesso, incidente e descarte, sem registrar o
valor. Reavaliar no lançamento, em mudança de operador e em suspeita de
comprometimento. Para substituir a raiz, suspender escritas, revogar sessões,
preservar a versão anterior sob controle, testar reprocessamento de campos,
índices e arquivos em cópia e preservar a verificabilidade histórica da
trilha. Não há troca transparente da raiz. Alterar apenas a variável pode
impedir a leitura. Exigir migração ensaiada, plano de reversão e conferência
independente antes de descartar a versão antiga.

### Inventário de logs e controle operacional

| Camada | Formato e conteúdo | Local, acesso e destino |
| --- | --- | --- |
| HTTP e falhas | JSON de produção com hora e fuso, método, rota registrada, status, duração, correlação, operador quando disponível e origem pseudonimizada. Classe do erro inesperado. | stdout do serviço. Restringir ao operador técnico e encaminhar a coletor independente sob TLS. Não incluir URL crua, corpo ou credenciais. |
| Aplicação | Eventos de autenticação, autorização, pacientes, leituras clínicas, comprovantes, administração e falhas de conferência. ID do objeto quando disponível e metadados filtrados. | PostgreSQL, tabela `audit_logs`. Leitura global administrativa, auditoria pessoal e conta de execução sem UPDATE, DELETE ou TRUNCATE na trilha. |
| Host, proxy, banco, cofre e leitor | Eventos de acesso, alteração, falha de serviço e segurança do dispositivo. | A definir pela operação. Validar minimização, formato, ACL, fuso, encaminhamento e verificação de alertas. Não inserir diagnóstico biométrico em logs gerais. |

Adotar [CIS 8.10 e 8.11](https://cas8.docs.cisecurity.org/en/latest/source/Controls8/)
como referência operacional para auditoria, com pelo menos 90 dias de guarda
e revisão no mínimo semanal. Definir prazo máximo, acesso e expurgo por
classe com a área de privacidade. Não remover linhas isoladas da cadeia.
A validação local não cobre custódia imutável, cópias externas, sincronização
de relógios nem alerta permanente.

## Verificação executada

- **404 testes passaram** em quatro processos com grupos disjuntos de
  282, 41, 41 e 40 casos, PostgreSQL 18.3 temporário, Windows e Python
  3.14.3. Cobertura combinada de instruções de `app` em **91%**, com
  428 de 5.019 instruções sem execução. Há testes novos de regressão,
  atualizações dos contratos existentes e verificação de consistência das
  matrizes. O conjunto não equivale a um teste para cada salvaguarda.
- `flake8`, compilação, `pip check` e Pyright com alvos Windows e Linux
  passaram. `pip-audit` não apontou avisos conhecidos nas resoluções de
  `requirements.txt` e `requirements.lock` na consulta. Esse resultado
  tem a data e o escopo do catálogo consultado.
- Verificação de instalação simulada com `--require-hashes` e pacotes
  binários locais para Windows e Linux x86-64 em CPython 3.14. Os 21
  pacotes de execução estão no inventário. O ensaio não executou os
  binários Linux. `docker compose config --quiet` passou. Sem o daemon
  Docker, a construção da imagem e o arranque dos contêineres não foram
  comprovados. A CI remota não foi executada.
- Em PostgreSQL local, o proprietário preparou uma base nova e o processo
  limitado validou o esquema e a chave. O perfil amplo foi recusado no
  teste de privilégios. Com o perfil restrito foram exercitados conta, MFA,
  cadastro, presença simulada, eventos e comprovante. Fizemos `pg_dump -Fc`,
  `pg_restore` em nova base e cópia separada do volume de recibos, com a
  mesma chave sintética e o backend de software. Foram conferidos o login,
  o estado do MFA, o cadastro decifrado, a cadeia e o conteúdo do recibo.
  O teste usa o mesmo host e não simula perda do cofre.
- Os lançadores PowerShell e Git Bash em Windows geraram dumps SQL e
  restauraram a massa de 60 pacientes sintéticos em dois novos bancos.
  Conferimos também a trilha e o comprovante nas duas restaurações SQL.
  O caminho comum [de transferência](../scripts/postgres_transfer.py)
  recusou um destino com dados e um backup em produção sem verificação
  de certificado. [Testes](../tests/test_database_transfer.py) validam
  a propagação de TLS sem herdar segredos de outros serviços. O recebimento
  de certificado real segue dependente da infraestrutura.
- A limpeza da aba foi exercitada em JavaScript isolado com relógio,
  eventos do histórico, comunicação entre abas e saída simulados.
  Conferir navegadores e estações reais antes da implantação.
- [Consistência das matrizes](../tests/test_security_evidence.py) verifica
  contagens, IDs, situações, evidência, encaminhamento e exclusões do Git.
  Na revisão, os IDs foram comparados com o CSV oficial do ASVS e as 18
  seções da especificação CIS. As frases do CSV são observações do projeto.
  Consulte os textos oficiais para o requisito integral.

### Desempenho e complexidade

[Medição HTTP desta revisão](medicoes-http-auditoria.csv) com 60 pacientes
fictícios sem fotos, cifra de software, papel de banco restrito, sessão
administrativa autenticada, um aquecimento por rota e 20 leituras sequenciais.
O cliente WSGI local incluiu a geração da resposta e a trilha de leituras.
Foi conferido o acréscimo de 20 eventos por rota. Sem navegador, proxy,
latência externa, concorrência ou leitor.

| Rota | Mediana | Máximo |
| --- | ---: | ---: |
| `/patients` | 11,04 ms | 12,92 ms |
| `/attendance` | 9,95 ms | 11,37 ms |
| `/api/patients` | 13,44 ms | 15,82 ms |

Os [tempos anteriores do serviço](medicoes-listagens.csv) mediram outra camada
e outra massa. Não subtrair os resultados para estimar custo da auditoria.
O ganho estrutural preservado é selecionar campos em lote sem decifrar foto
e modelo para a lista. A [seleção individual](fluxo-recepcao.md) substituiu o seletor completo após esse ensaio. A ordenação de nomes cifrados,
o custo do PBKDF2, a validação da cadeia ao iniciar e a gravação serializada
de eventos precisam de teste sob o volume previsto. Registrar também latência
p95, memória, espera de conexão e tempo de recuperação da implantação.

Manter um processo de aplicação na demonstração. O limitador HTTP local
não coordena réplicas. Usar transações, bloqueio por paciente e compensação
da geração de recibo onde já existem. Não introduzir fila, cache de prontuário
ou outro serviço sem medir a necessidade. Banco, arquivo e evento não formam
uma única transação. Prever reconciliação após interrupção do volume.

Uma busca por padrões de tokens, chaves privadas, DSNs e campos de segredo
nos 180 arquivos elegíveis para o Git não apontou credenciais reais. Há valores
fictícios em testes. Esta triagem não substitui uma verificação especializada
do histórico e dos artefatos na data de publicação.

## Condições de liberação ainda em aberto

| Responsável | Evidência de saída necessária |
| --- | --- |
| Integração e segurança | Canal confiável da captura, terminal e finalidade vinculados ao paciente, proteção contra repetição, validade curta, prova de origem, decisão de limiar, qualidade, indisponibilidade e alternativa assistida auditável. Ver [NIST SP 800-63B-4](https://pages.nist.gov/800-63-4/sp800-63b.html#biometrics) como referência técnica e [contrato do leitor](integracao-biometrica.md). |
| Operação | Imagem construída e inspecionada, TLS com cadeia verificada, host e banco restritos, relógios sincronizados, proteção dos terminais, cofre, corpus de senhas aprovado, scanner de imagens e coleta independente de logs. Ensaio de perda e recuperação em ambiente segregado. |
| Gestão e privacidade | Aprovação de papéis e finalidades, revisão de acessos e identidades, prazo e prova de descarte, treinamento, fornecedores, responsáveis e exercício de incidentes. O repositório não executa esses processos. |
| Avaliação independente | Verificar a versão implantada, confirmar o nível de segurança solicitado para dados reais, documentar exceções, corrigir e retestar. Anexar evidência e data por ID. |

Antes de divulgar a demonstração, configurar MFA fora da gravação, conferir
todas as telas e não incluir QR, códigos, terminais, segredos, amostras reais
ou arquivos de atendimento. Para distribuir o código, revisar novamente
o conteúdo do Git, ativar canal de relato privado e decidir a licença.
Não houve publicação nesta revisão.
