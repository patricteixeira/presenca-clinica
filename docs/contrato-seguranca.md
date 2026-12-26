# Contrato de segurança e minimização

Escopo da versão local de demonstração. O domínio é o registro de uma presença
por paciente e por atendimento. A camada HTTP cuida dos limites, da sessão e
da autorização. Os serviços decidem quais dados são necessários e quando um
atendimento pode ser confirmado. Os repositórios aplicam o escopo nas consultas
e garantem as transições atômicas.

## Entradas e respostas

| Entrada | Restrições | Saída esperada |
| --- | --- | --- |
| Formulários POST | Até `MAX_FORM_BYTES` bytes, uma ocorrência por chave, formulário URL-encoded, sem arquivos anexos | 413 por excesso, 400 para formato ou cardinalidade inválidos. Nenhum valor biométrico devolvido em erro. |
| Foto opcional | Texto vazio ou data URL JPEG em Base64 estrito. Até 80.000 bytes antes e depois da normalização. Até 1.024 por 1.024 pixels, um quadro, sem conteúdo após o marcador final | Decodificar a imagem por inteiro, converter para RGB e gerar JPEG sem metadados de origem. Falha de leitura ou limite gera erro de validação. |
| Unidade do observador | Inteiro positivo ou ausência de unidade, obtido da sessão. Apenas administrador tem escopo global | Contas de atendimento e auditoria veem pacientes com a mesma unidade, inclusive quando ambos não têm unidade. Aplicar a listas, contagens, busca, registros, seletores e leitura individual. |
| Cadastro MFA | Proposta emitida pelo servidor para a sessão pendente, validade de 5 minutos, 10 códigos de recuperação, TOTP e CSRF | Proposta inválida ou vencida recebe 400. Sem ativação e sem códigos definidos pelo cliente. Repetição de falhas sujeita a bloqueio. |
| Confirmação do segundo fator | Código numérico de 6 dígitos ou código de recuperação de uso único | Aceitar apenas o passo corrente de 30 segundos e uma única vez, inclusive no cadastro. Trocar o identificador da sessão e o CSRF ao ativar. Apenas sessão pendente ainda válida pode mudar de estágio. Estado desconhecido revoga a sessão. Reset administrativo revoga todas as sessões do alvo. |
| Reautenticação | Sessão ativa, senha, escopo, motivo e alvo quando exigido | Girar cookie e CSRF ao conceder a autorização. Atualização condicionada ao token atual e à validade da sessão. Usar prefixo __Host- nos cookies de sessão e do login com APP_FORCE_COOKIE_SECURE. |
| Cadastro e conferência de presença | Modelo do tipo BiometricTemplate do conector ativo com digest não vazio. Falha de matrícula recusa o cadastro sem expor o erro do SDK. Resultado `BiometricVerification` desse mesmo conector com indicadores booleanos, equipamento disponível, correspondência positiva e pontuação numérica finita | Em falha, nenhum registro ou comprovante. Mensagem externa sem detalhes do conector. A ficha usa identificadores dos registros de entrada e saída, sem derivar assinaturas da biometria. |
| Seletor de presença | Escopo da sessão e pacientes ativos com modelo | Lista de `AttendanceCandidate(id: int, full_name: str, document_id: str, medical_record: str)` por ID decrescente. Uma consulta, sem carregar foto, modelo ou procedimentos. Documento e prontuário mascarados na tela. |
| Página web e API de pacientes | Busca textual, limite e deslocamento inteiros, unidade da sessão | Par com lista de `PatientSummary` e total inteiro. Cada resumo traz ID inteiro, nome, documento, prontuário, telefone e nascimento em texto, data de atualização opcional, procedimentos em tupla e dois booleanos de presença de foto e biometria. Sem carregar os dois conteúdos. Consultar procedimentos em lote, preservando ordem e filtros. A rotina interna de página completa continua disponível para os scripts locais. |
| Inicialização | `APP_ENV` em `development`, `test` ou `production`. Produção exige chave própria de pelo menos 32 caracteres, HTTPS, cookie seguro, cifra em repouso e conector físico, com setup web e exceções de demonstração desligados | Erro de configuração antes da abertura do servidor se os requisitos falharem. Demonstração local continua com o simulador. |

Quando uma migração de campos cifrados alterar dados, o adaptador PostgreSQL
recebe o caminho lógico da base e atualiza estatísticas apenas de pacientes
e presenças no esquema ativo. Não há retorno de dados nem análise global.

O log HTTP opcional recebe a rota registrada ou uma classificação fixa para
rotas desconhecidas. O caminho enviado pelo navegador e a consulta não entram
nesse log. A automação de CI gera credenciais efêmeras por execução do banco
de teste e publica o serviço apenas em loopback.

O ambiente de validação usa PostgreSQL descartável, dados sintéticos e versões
de execução fixadas. A integração física requer verificação independente.

## Segunda revisão de aceite

O domínio continua sendo presença clínica. Autenticação e controle de acesso
são serviços de apoio. As regras valem para a interface e a API. O laboratório
usa somente uma base descartável.

| Operação | Entradas e restrições | Saída, efeito e recusa |
| --- | --- | --- |
| Busca de pacientes | `POST /patients/search` e `POST /api/patients/search` com CSRF e texto `q` de até 120 caracteres, página opcional na URL | HTML ou JSON com o escopo atual. A paginação reenvia a busca no corpo. GET de lista sem filtro continua aceito. Não admitir `q` em URL nessas rotas. |
| Parâmetros | Máximo de 16 pares de consulta, valor único por chave, sem cruzar formulário e consulta. IDs decimais ASCII positivos até 2.147.483.647 e página entre 1 e 1.000.000 | HTTP 400 em ambiguidade, caracteres nulos, IDs de caminho fora do intervalo ou paginação inválida. TRACE não disponível. API e POST inseguros recusados quando HTTPS é obrigatório. |
| Preparação de segredo | Texto literal de 12 a 128 caracteres, sem cortar espaços. Bloquear nome de usuário e contexto previsível e consultar lista local de resumos SHA-256 em hexadecimal com um por linha, proveniente de senhas comuns e comprometidas compatíveis com a política | Configuração `APP_PASSWORD_DENYLIST` obrigatória em produção com pelo menos 3.000 registros únicos válidos, lista adicional de comprometimentos e manifesto conforme o [contrato atualizado](contrato-controles-l1-l2.md). Ausência tolerada na demonstração sintética. Não consultar serviços remotos nem armazenar a senha consultada. |
| `GET /account` e `POST /account/password` | Sessão ativa, CSRF, `current_password`, `new_password`, `code` de segundo fator válido. Identidade determinada pela sessão. Proibir repetição da senha atual | Exibir conta e sessão atual. Confirmação por senha e MFA. Troca transacional revoga sessões, limpa cookie e redireciona ao login. Resposta 400/403/429 sem eco de credenciais em falha. |
| Administração | `users:manage` exige confirmação de senha, segundo fator e motivo. `POST /users/revoke-sessions` exige CSRF e `user_id` positivo ou `all`. Reset de MFA exige confirmação de identidade e não admite reset próprio. | Invalidar sessões sem alterar conta ou senha. Auditar. Somente administrador vê toda a trilha, outros auditores veem os eventos de sua própria conta. |
| Limites | Escopos persistentes independentes para senha, segundo fator, reautenticação e conferência de paciente. Contador por identidade e por origem | Usar limiares e janela de login, sem limpar falhas de outro fluxo. Nova senha válida não elimina o contador de MFA. HTTP 429 no bloqueio. |
| Escopo de escrita | Paciente ativo, unidade validada novamente sob o bloqueio de operação para editar, retirar e confirmar presença. Em produção, recepção e auditoria precisam de unidade ativa | Recusar divergência sem alterar o paciente. Uma única sessão por usuário, inclusive com criações simultâneas. Alteração administrativa revoga sessões do alvo na transação. |
| Segurança HTTP | Redirecionamento interno, CSRF ASCII, proteção contra POST entre sites, cabeçalhos de isolamento, resposta sem cache, saída visível, limpeza da aba e do navegador ao encerrar | Resposta genérica em falha. Registrar evento, rota reconhecida e correlação sem corpo, consulta, segredo nem IP bruto no log web. |
| Implantação | DSN de produção com verificação integral do servidor, privilégios mínimos, aplicação sem credenciais de inicialização do PostgreSQL, separação do passo de migração. Chaves locais criadas com acesso restrito | Bloquear configurações inseguras antes de servir. Versões e integridade verificáveis para instalação. Testar restauração em base sintética isolada. |
| Evidências | ASVS 5.0.0 cumulativo L1 e L2 e CIS Controls v8 | Cada ID é único, tem situação, evidência ou justificativa e indicação do trabalho externo. Não promover ausência de tecnologia a aprovação. L3 continua separado. |

### Perfis de execução e ciclo da conta

* Uma conta sem autenticação completa há pelo menos 45 dias perde acesso.
  A referência inicial é a criação ou a reativação administrativa. Para contas
  migradas sem histórico, conceder uma janela única a partir da migração.
  Só concluir MFA atualiza o último acesso. O administrador documenta a revisão
  e desativa e reativa a conta para reabrir a janela.
* O processo de preparação recebe o DSN do proprietário, chave e, opcionalmente,
  dados iniciais do administrador. O processo web recebe uma conta distinta,
  sem DDL no esquema, sem alteração ou remoção da trilha e sem os segredos de
  bootstrap. `APP_SCHEMA_PREPARED=true` seleciona esse fluxo também em laboratório.
  Com `APP_ENV=production` ele é obrigatório. Validar trilha antes de servir.
* O JSON de produção admite só metadados HTTP tipados pela aplicação, origem
  pseudonimizada e nome da classe de erro. O estado público do leitor não
  inclui diagnósticos do driver. A distribuição aceita rodas binárias com
  SHA-256 fixado para CPython 3.14, Windows e Linux x86-64.

* Novos códigos de recuperação têm 24 símbolos aleatórios em seis grupos de
  quatro, separados por hífens. Entradas permitem colagem. Códigos anteriores
  de oito símbolos com PBKDF2 e sal individual ainda funcionam uma vez.
  Recusar resumos antigos sem sal. Preservar TOTP e o fluxo de recadastro.
* O arquivo de chave de desenvolvimento é criado com exclusividade e modo
  0600 em POSIX. Recusar arquivo vazio ou link simbólico. Windows requer
  ACL adequada da pasta. Links de comprovação e paginação usam escape HTML.

* O texto de simulação `biometric_sample` só pode ser submetido no
  laboratório. Até existir captura autenticada, produção recusa amostra web
  preenchida com HTTP 403 antes de chamar o conector. A interface esconde
  o campo e explica o bloqueio. A edição de outros campos continua possível.
* Uma leitura clínica bem-sucedida registra ação, operador e rota parametrizada
  na trilha. Quando há paciente ou registro individual, usar seu ID interno,
  sem texto pesquisado. Não emitir evento de sucesso em erro.
* Em produção recusar o envelope de software v1 e limites HTTP desativados.
  Usar a versão autenticada atual. Conferir e migrar legados em ambiente
  isolado antes do corte. Rejeitar prazos de sessão superiores aos padrões.

* Unidade recebida em formulário de administração deve ser uma unidade ativa
  existente ou a opção explícita sem unidade (vazio ou zero). Recusar entrada
  inválida com HTTP 400 antes de gravar. A opção vazia não permite ativar conta
  de recepção ou auditoria em produção. Atribuições de não administradores
  continuam limitadas pela sessão.
* A carga sintética por script é exclusiva de `development` e `test`. Recusar
  produção e ambiente desconhecido antes de criar serviços, mesmo que haja
  uma antiga variável de liberação no ambiente.

### Transferência operacional do PostgreSQL

Os comandos de backup e restauração aceitam URLs PostgreSQL com usuário, host,
porta opcional e banco simples. A origem vem de `PRESENCA_DATABASE_URL` e o
destino de `PRESENCA_RESTORE_URL`. Os parâmetros anteriores dos lançadores
continuam disponíveis para indicar o destino. Preferir injeção pelo ambiente
para manter senhas fora do histórico. As opções TLS foram ampliadas no [contrato complementar](contrato-controles-l3.md)
para autenticação mútua em produção. Recusar repetições, opções desconhecidas e
transporte sem `verify-full` em produção ou fora do loopback.

Fornecer as opções ao libpq exclusivamente pelo ambiente dos processos filhos,
sem avaliar comandos montados a partir do DSN. Backup produz um diretório
privado com `backup_postgresql.sql` somente depois do sucesso. Restauração
aceita arquivo ou diretório confiável, usa `psql -X` em transação única e
interrompe no primeiro erro. Preservar a opção de criar um destino novo.
Recusar destino já ocupado e nunca fazer troca automática da base em uso.
