# Presença Clínica · Revisão do ASVS 5.0.0 L3

**Decisão de uso** — Demonstração local em 127.0.0.1 com banco descartável, identidades fictícias e biometria simulada. **Uso clínico, digitais reais e exposição pública do serviço continuam bloqueados.** Esta é uma revisão de engenharia com evidências locais. Não há certificação ou validação independente de L3.

## Escopo e contagem

A [revisão complementar dos oito controles](revisao-controles-l3.md) levou
quatro deles de parcial a evidência local. Abaixo constam os totais atualizados.
Na etapa anterior eram 54 com evidência local e oito parciais. O
[contrato complementar](contrato-controles-l3.md) detalha as condições de uso.

A [matriz de 345 requisitos](matriz-asvs-5.csv) preserva a situação inicial e a avaliação de L1 e L2. Filtre `Nível mínimo` por `L3` para consultar os 92 itens desta etapa. Cada linha informa o limite da evidência e o próximo passo. Os IDs foram confrontados com o [CSV da edição 5.0.0](https://github.com/OWASP/ASVS/blob/v5.0.0/5.0/docs_en/OWASP_Application_Security_Verification_Standard_5.0.0_en.csv) do [OWASP ASVS](https://asvs.owasp.org/downloads/). O hash SHA-256 da cópia usada foi `98c8fe911b9edb403af8ee05d3ce8201ecac2659e313b053890a62847cdcf680`.

| Nível mínimo | Evidência local | Parcial | Externo | Não aplicável | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| L3 | 58 | 4 | 10 | 20 | 92 |
| [L1 e L2 após revisão dos 24](revisao-controles-l1-l2.md) | 151 | 15 | 15 | 72 | 253 |
| Catálogo completo | 209 | 19 | 25 | 92 | 345 |

Evidência local pode ser teste, inspeção do código ou documentação, conforme o requisito. Itens sem tecnologia correspondente ficam fora da avaliação de aderência. A linha do catálogo usa os níveis mínimos. O aceite integral L3 exige também verificar as condições adicionais abaixo e sanar as pendências aplicáveis dos níveis anteriores. Ver [revisão anterior e CIS v8](aceite-seguranca.md) e [contrato da implementação](contrato-l3.md).

| Requisito com regra adicional | Situação ao elevar a L3 |
| --- | --- |
| 3.4.3 | Política de scripts por resposta com nonce aleatório de 24 bytes e receptor restrito de violações. Conferir a [orientação de CSP do OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Content_Security_Policy_Cheat_Sheet.html). |
| 6.3.3 | Falta autenticador de hardware resistente a phishing e com ação intencional do operador. TOTP e a futura digital do paciente têm funções diferentes. A [referência de autenticação do NIST](https://pages.nist.gov/800-63-4/sp800-63b.html) detalha a resistência a phishing. |
| 6.6.1 e 10.4.3 | Sem telefonia para autenticação nem emissor OAuth. Reavaliar se introduzidos. |
| 12.1.2 e 13.3.1 | Exigir sigilo futuro na terminação real e gestão isolada de segredos apoiada em hardware. |
| 16.3.2 | As verificações de permissão nas rotas administrativas e operacionais registram mapa de decisões. O resultado HTTP é separado, inclusive se a unidade ou o CSRF barrar uma operação permitida pelo papel. Leituras clínicas registram evento específico. Conferir retenção, integridade e ingestão independente no ambiente. |

## Como o operador fica protegido

- A unidade, o papel, a atividade da conta e a sessão vêm do servidor. O operador não recebe acesso por informar um ID, estar na rede interna ou usar determinado equipamento. Com a sessão ativa, a aplicação exige nova confirmação nas operações sensíveis. Alterar permissões encerra sessões e cancela autorizações pendentes.
- A decisão é determinística. Com valores padrão, 15 minutos de ociosidade encerram a sessão. A reautenticação tem janela de até 10 minutos e escopo próprio. Em uma janela de 15 minutos, cinco falhas da identidade ou dez da origem levam a bloqueio por 15 minutos. A conferência de presença tem contagem separada por paciente e origem e intervalo mínimo configurado de três segundos entre confirmações pela web. Conferir os valores efetivos de `app/config.py` ao implantar.
- Para [papéis, objetos e campos](aceite-seguranca.md), a unidade restringe consultas e mutações de pacientes. Documento, prontuário e telefone aparecem mascarados nas listas. A abertura explícita da ficha usa dados necessários ao trabalho autorizado. A edição pertence aos papéis com essa permissão e o comprovante exige nova confirmação vinculada ao registro. Falta de sessão leva ao login, MFA pendente leva à verificação, falta de permissão resulta em recusa. Escopo ou alvo incompatível exige nova confirmação.
- Em cada requisição com sessão, o servidor compara o resumo autenticado do navegador. Em produção também compara o endereço de origem. Cabeçalhos encaminhados dependem da configuração de proxies confiáveis. Mudança encerra a sessão e gera um aviso. O navegador pode mudar de versão e redes móveis podem trocar de IP. Uma nova autenticação é esperada nesses casos. Esses atributos não comprovam a identidade física do dispositivo. Não se usa geolocalização. Em produção o TOTP usa a referência do PostgreSQL autenticado, com desvio máximo de cinco segundos. A sessão administrativa também exige certificado validado e avaliação vigente do terminal.
- Em produção, o par de operações de alto impacto definido nesta revisão é a remoção de paciente e o reset de MFA. A implantação designa administradores independentes por `APP_APPROVER_IDS`, usando somente IDs já provisionados e revistos. Sem ao menos dois IDs válidos, votar é proibido. Para recuperar um dos aprovadores, devem existir outros dois elegíveis. O primeiro voto dura dez minutos e não executa a operação. O segundo deve ser de outro administrador, sobre a mesma revisão e o mesmo alvo. O reset remove o fator e as sessões na transação que consome os votos. A anonimização revalida o cadastro sob bloqueio. Se houver falha posterior, reiniciar a aprovação. Infraestrutura deve proteger a configuração contra alteração pela conta web.
- Recuperar senha exige autorização presencial de outro administrador, CSRF, TOTP e reserva ainda válida. O próprio titular escolhe a senha. A janela dura 15 minutos. O consumo dos fatores, a troca de senha e a revogação de sessões são atômicos. Se a pessoa perder também os fatores, não há atalho pelo formulário. Escalonar para validação institucional de identidade.
- O painel e a conta apresentam somente o último aviso por até sete dias. Login limpa avisos, autorizações, uso diário e votos vencidos. Expiração é verificada mesmo antes da limpeza. A trilha de auditoria continua independente do aviso. Um canal independente de alertas exige integração externa.

## Navegador e processamento de conteúdo

Usar navegador atualizado em HTTPS ou loopback com JavaScript, cookies HttpOnly e SameSite, CSP com nonce, COOP, CORP, Web Crypto, Fetch e BroadcastChannel. O navegador deve aplicar bloqueio de molduras e de detecção automática de tipo. Sem JavaScript aparece aviso estático. O script avisa sobre contexto inseguro ou recursos ausentes. A indicação é orientativa. Não atesta todas as políticas do navegador. A câmera, quando autorizada, faz foto de cadastro e não participa da confirmação da digital.

O HTML contém o nonce dos scripts locais. O receptor aceita apenas relatório CSP limitado e não grava os campos. A imagem JPEG é limitada a 80.000 bytes e a 1.024 × 1.024, decodificada e regravada sem metadados. Cada operador pode submeter até 100 imagens e até 8.000.000 bytes no campo de foto por dia do banco, incluindo substituições e tentativas reservadas antes de validar. As cotas não substituem monitoramento de espaço total.

## Capacidade, falhas e componentes críticos

| Recurso | Limites e resposta |
| --- | --- |
| Waitress | 8 threads, até 4 operações caras por vez, no máximo 2 por origem, 100 conexões por processo, inatividade de 30 s, cabeçalho de 8.192 bytes e corpo de até 262.144 bytes no servidor. Fila da borda, limites por origem e encerramento de conexões lentas devem ser confirmados na implantação. |
| psycopg e PostgreSQL | Um pool por endereço de conexão e processo, mínimo zero e máximo 10 por padrão. Produção exige capacidade de pelo menos 10. Espera e conexão de 4 s, até 16 aguardando, ciclo de reconexão limitado a 5 s. Transações devolvem conexão ao sair. Bloqueio de 3 s e comando de 10 s. Saturação retorna 503 com Retry-After. Dimensionar o total pelos processos e reservar conexões para operações que mantêm um bloqueio enquanto consultam outro repositório. |
| Arquivos e comprovantes | Um arquivo por registro, nome interno, criação exclusiva e fechamento por contexto. Diretório exclusivo do serviço em disco local. Falha do comprovante aciona compensação. Banco e disco não oferecem transação conjunta. Ensaiar queda e reconciliação. O prazo de E/S depende do sistema operacional. |
| JPEG, QR e modelos | simplejpeg processa dados binários nativos após limites, qrcode gera conteúdo local, Jinja escapa campos. Revalidar atualizações e preservar a separação entre conteúdo confiável e campos do usuário. |
| Provedor biométrico | O adaptador executa código no processo. Manter simulador restrito à demonstração. O SDK futuro precisará de origem verificada, isolamento, limite de concorrência, prazo de resposta, autenticação e bloqueio de repetição antes de aceitar captura. |
| Contêiner e instalação | Dockerfile restringe índice e hashes de wheels. Compose restringe escrita do serviço web aos volumes e área temporária, sem capacidades adicionais nem elevação de privilégio. Validar em runtime Linux. |
| Serviços de saída | A aplicação de demonstração não chama APIs externas de login, e-mail, armazenamento ou análise. Não há repetição automática de mutações clínicas em caso de falha. Conferir o histórico antes de repetir um registro. |


## Inventário criptográfico e migração

Executar `python -m scripts.crypto_inventory` a cada alteração de dependência ou integração. Comparar a lista de usos de bibliotecas e chamadas nativas com as superfícies abaixo e com os dois arquivos de dependências fixadas. O inventário estático cobre os módulos reconhecidos no Python da aplicação. Componentes nativos, bibliotecas transitivas, firmware e proxy exigem inventário de versão e fornecedor na implantação.

| Superfície | Proteção e dependência | Renovação |
| --- | --- | --- |
| Senha do operador e códigos de reserva | PBKDF2-HMAC-SHA256 com sal por entrada, 600 mil iterações na senha nova e 100 mil na reserva. Códigos de uso único. | Revisar parâmetros semestralmente e diante de incidente. Quando a política mudar, exigir renovação controlada e recadastro dos fatores legados. |
| TOTP e sessões | PyOTP, semente protegida em repouso, contador de uso persistente, identificadores aleatórios e resumos autenticados. Nonces CSP e CSRF usam o gerador do sistema. | Revogação imediata em perda, troca de dispositivo ou desligamento. Reavaliar concessões e aprovadores mensalmente. |
| Campos, fotos e recibos | DPAPI no perfil Windows compatível ou AES-256-GCM no envelope de software, nonce novo e contexto autenticado por finalidade. Leitura legada fica restrita à migração. | Custodiar perfil e chaves de recuperação. Revisar trimestralmente a idade, volume e permissões das chaves. Planejar migração anual ou emergencial sob suspeita. |
| Índices, tokens e auditoria | A chave da aplicação participa de derivações e HMAC. A trilha exige a chave original para verificação. | Segregar acesso entre ambientes. Não substituir a variável diretamente em base com dados. Manter trilhas anteriores verificáveis. |
| PostgreSQL, TLS e futuros dispositivos | Credenciais distintas de proprietário e serviço, certificados do banco e proxy e identificação futura do sensor. | Proposta de rotação da conta técnica em até 90 dias, renovação de certificado 30 dias antes do vencimento ou no primeiro terço restante se mais curto. Remover credencial de bootstrap após preparar. |

O calendário é uma proposta operacional para validação do responsável. Não há rotação de infraestrutura automática comprovada. Em incidente, isolar o serviço, invalidar sessões e acessos afetados, preservar evidências e preparar novas chaves em ambiente separado. Para mudar a criptografia, versionar formato e identificador da chave, criar cópia protegida verificável, migrar em lotes reproduzíveis e testar leitura das versões anterior e nova. Reconstruir índices, validar recibos, totais e trilhas em restauração isolada. Preservar verificadores anteriores sob custódia e só então autorizar a troca e a retirada das chaves antigas. A automatização completa dessa migração não integra esta versão.

Para transição pós-quântica, começar pelos protocolos de chave pública do banco, da borda, de autenticadores e de dispositivos. Inventariar vida útil de dados e certificados, obter suporte dos fornecedores, testar interoperabilidade de suites padronizadas em homologação, medir impacto e definir reversão antes da troca. Não alterar a proteção simétrica de arquivos por simples mudança de protocolo TLS.

## Testes e limites das conclusões

Execução em Windows com Python 3.14 e PostgreSQL 18 dedicado, sem dados da instalação original. A suíte foi dividida em quatro conjuntos disjuntos e a cobertura foi combinada.

| Evidência | Resultado observado |
| --- | --- |
| Suíte Python | **451 testes passaram**, com 24 novos na revisão complementar. 92% de cobertura de linhas da aplicação. |
| Consistência | 345 IDs oficiais únicos, 92 de nível mínimo L3, sete requisitos anteriores com condições adicionais e 153 salvaguardas CIS previamente avaliadas. |
| Qualidade | Flake8 com complexidade máxima 10 e Pyright nos alvos Linux e Windows sem erros. Compilação, pip check e validação da configuração Compose passaram. |
| Dependências | pip-audit sobre requirements.lock não informou vulnerabilidades conhecidas na consulta. O resultado depende do catálogo no momento da execução e não cobre o sistema operacional ou o firmware. |
| Conta restrita | Banco descartável separado com grants de scripts/grant_runtime.sql, verificação da role web, limpeza, cota de foto, aprovação de revogação de MFA e anonimização de paciente fictício. |
| Concorrência local | 80 operações em oito threads na conta limitada, alternando 40 consultas de conta e 40 gravações de auditoria, com verificação da cadeia ao final. Mediana de 22,22 ms, 95º percentil de 47,91 ms e máximo de 59,93 ms. Uma execução de serviços em máquina compartilhada. Não mede latência de rede ou leitor. |
| Verificação de interface | Três sessões isoladas no Chromium, com a regra de dupla aprovação da administração ativada em laboratório. Dois administradores reautenticados confirmaram o mesmo reset. O primeiro voto manteve o MFA, o segundo encerrou a sessão do titular. Conferida também a abertura da tela de recuperação. |
| Fluxo de demonstração | Chromium sem interface visível, autenticação real antes de gravar, 12 pessoas fictícias e passagem de sete para oito presenças. Busca, histórico, simulação, registro, ficha e painel. |

Para reproduzir, siga o [ambiente de testes](../README.md) com PostgreSQL descartável e execute `python -m pytest -q tests -k "l3_ or controls_"` e `python -m pytest -q tests`. A matriz confere classificação e rastreabilidade. Um teste de consistência do CSV não substitui validação funcional. Antes de atualizar base existente, faça backup e execute a [preparação do esquema](../DEPLOY.md) separadamente com o proprietário. Sessões anteriores sem vínculo de contexto exigirão novo login.

## O que impede o aceite clínico

1. **Hardware e identidade**. Leitor homologado, vínculo da captura com ato clínico, assinatura da mensagem, antirrepetição e ensaio do dispositivo. Autenticador físico resistente a phishing para o profissional e postura verificável do terminal são exigências separadas.
2. **Infraestrutura**. Domínio, HSTS preload, TLS e revogação, ECH, HTTP/2 ou HTTP/3 quando aplicável, comunicação interna, memória protegida, relógio confiável, cofre isolado, rotação, ingestão de logs e ensaios da imagem Linux. Foi validada a configuração Compose, sem execução da imagem.
3. **Validação dependente do ambiente**. Distribuições de latência de autenticação, garantias das bibliotecas de tempo constante, tratamento de dados em memória e equidade de recursos sob carga real. O teste local não resolve esses quatro pontos.
4. **Decisão de retenção**. O [comando de revisão](dados-e-privacidade.md) conta por idade sem abrir conteúdo, e pode limpar controles técnicos vencidos. Prazos e exceções para prontuários, cópias de segurança e trilhas exigem política do responsável pelo tratamento. O descarte automático de registros clínicos permanece desabilitado. Aprovar prazos, configurar o agendamento correspondente e validar restauração antes de operar com dados pessoais.

Os itens 3 e 4 registram limites que não se resolvem apenas conectando um leitor. A matriz distingue o que tem evidência, o que depende de confirmação e o que está ausente.
